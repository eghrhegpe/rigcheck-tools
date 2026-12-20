# -*- coding: utf-8 -*-
"""bone_views.py — 骨骼绑定三视图（骨笼 + 权重热图），看「骨在不在管里、权重有没有串」

    blender -b asset.blend -P _rigcheck/bone_views.py -- \
        --bone DEF-f3.03.R [--part arm_R] [--ortho 0.16] [--out dir] [--json o.json] [--px 1100]

为什么要有（ADR-009 §二十.65 十九补十二）：指骨这种小尺度绑定，单张透视图看不出
「骨偏到蹼里」或「权重串到邻指」；结论一直是靠数字（POS 骨中点离面、POSE 管外位移）在撑。
这里补一套**定点三视图**：选一根骨，自动出两个通道 × 三个正交视角，拿图核对同一件事。

通道 A `cage`：网格只留线框（Wireframe 替换原面）+ 骨轴实体（锥柱 + 关节球）→ 透过网格看骨
通道 B `heat`：顶点色 = 该指链权重（0 蓝 → 1 红），网格平涂 → 一眼看出权重边界
三视角：沿掌面法线 n（俯视）、沿切向 t = Y×n（侧视）、沿指链轴（轴向端视）

口径：这是**单骨特写**，用来看绑定细节；整体三视图仍走 shots_compare / hand_views。
"""
import tempfile
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from proc_io import write_json  # noqa: E402
from bone_geom import point_seg_dist, world_seg  # noqa: E402

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))


def chain_prefix(bone):
    """`DEF-f3.03.R` → `DEF-f3`；`DEF-thumb.02.L` → `DEF-thumb`。"""
    parts = bone.split(".")
    if len(parts) >= 3 and parts[-1] in ("L", "R"):
        return ".".join(parts[:-2])
    return parts[0]


def same_side(name, side):
    """骨名是否属于指定侧（侧标记在末段或 `.L.001` 这类中段）。无侧别时一律 True。"""
    if side not in ("L", "R"):
        return True
    return name.endswith("." + side) or ("." + side + ".") in name


def chain_members(arm, bone):
    """同链、**同侧**的骨（2026-12-19 修：原来只用 startswith(pre+'.')，左右手同名指链会混进来）。"""
    pre = chain_prefix(bone)
    side = bone.split(".")[-1]
    out = [b for b in arm.data.bones
           if b.name.startswith(pre + ".") and same_side(b.name, side)]
    out.sort(key=lambda b: b.name)
    return out


def frame(axis, n):
    """三视图基：给指链轴与掌面法线，返回 (n, t, axis) 三个已归一化的方向。

    2026-12-19 修：法线 n 与轴 axis 平行时投影为 0，原来会得到零切向量 t 与不垂直的 n；
    现在退化时改用「轴 × 最小分量基向量」构造垂向。
    """
    axis = np.asarray(axis, float)
    axis = axis / (np.linalg.norm(axis) + 1e-12)
    n = np.asarray(n, float)
    n = n - np.dot(n, axis) * axis
    nr = float(np.linalg.norm(n))
    if nr < 1e-6:                      # 平行退化：任选一个与轴不共线的基向量叉积
        up = np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
        n = np.cross(axis, up)
        nr = float(np.linalg.norm(n))
    n = n / (nr + 1e-12)
    t = np.cross(axis, n)
    return n, t / (np.linalg.norm(t) + 1e-12), axis


def heat_rgba(w):
    """权重→颜色：0 蓝、0.5 青绿、1 红（纯函数，单测）。"""
    w = min(max(float(w), 0.0), 1.0)
    if w <= 1e-6:
        return (0.86, 0.86, 0.86, 1.0)          # 没权重＝中性灰，别整只手一片蓝
    if w < 0.5:
        k = w / 0.5
        return (0.86 - 0.36 * k, 0.86 + 0.0 * k, 0.86 - 0.42 * k, 1.0)   # 灰→青
    k = (w - 0.5) / 0.5
    return (0.5 + 0.45 * k, 0.86 - 0.55 * k, 0.44 - 0.36 * k, 1.0)        # 青→红


PALETTE = [(0.90, 0.22, 0.22), (0.24, 0.44, 0.90), (0.20, 0.72, 0.28),
           (0.96, 0.72, 0.12), (0.62, 0.28, 0.86), (0.12, 0.68, 0.70),
           (0.95, 0.42, 0.70), (0.55, 0.55, 0.18), (0.42, 0.76, 0.95),
           (0.72, 0.38, 0.12), (0.60, 0.92, 0.62), (0.50, 0.50, 0.50)]


def srgb_lin(c):
    """sRGB→线性：顶点色属性按线性存，不转会整体发白发粉（单测）。"""
    c = float(c)
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def lin(rgba):
    """把 sRGB 颜色转成顶点色属性要的线性值。"""
    return (srgb_lin(rgba[0]), srgb_lin(rgba[1]), srgb_lin(rgba[2]), 1.0)


def palette_rgba(i):
    """第 i 根骨的调色板色：12 色轮转，第二轮起整体压暗 30%（避免同名色混淆）。"""
    i = int(i)
    k = i // len(PALETTE)
    r, g, b = PALETTE[i % len(PALETTE)]
    f = 0.70 ** k
    return (r * f, g * f, b * f, 1.0)


def seg_rgba(k):
    """链内分段色：远端红 / 近端蓝；越界返回中性灰（纯函数）。"""
    return [(0.90, 0.35, 0.30, 1.0), (0.35, 0.80, 0.45, 1.0),
            (0.35, 0.60, 0.90, 1.0)][k] if 0 <= k < 3 else (0.86, 0.86, 0.86, 1.0)


def dist_to_seg(P, a, b):
    """点集 P (n,3) 到线段 a→b 的最短距离（n,）。转发 core.geom.seg_dist（全仓唯一实现）。"""
    return point_seg_dist(P, a, b)


def _cyl(name, p0, p1, r0, r1, mat):
    """沿 p0→p1 建一个锥柱（骨轴代理）。"""
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    L = float(np.linalg.norm(p1 - p0))
    if L < 1e-6:
        return None
    bpy.ops.mesh.primitive_cone_add(vertices=10, radius1=r0, radius2=r1, depth=L,
                                    location=(0, 0, 0))
    ob = bpy.context.object
    ob.name = name
    mid = (p0 + p1) / 2
    ob.location = mid
    d = (p1 - p0) / L
    from mathutils import Vector
    ob.rotation_euler = Vector(d).to_track_quat("Z", "Y").to_euler()
    ob.data.materials.append(mat)
    return ob


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    from core import hand_views as hv
    from core import hand_finger_count as fc
    from core import pose_prims as ps

    mode = str(o.get("mode", "heat"))          # heat | seg | dom
    stray_tol = float(o.get("stray-tol", 0.012))
    cross_margin = float(o.get("cross-margin", 0.003))   # 输给最近指骨超过 3mm 才算串
    bone = str(o.get("bone", ""))
    if not bone:
        print("BONE_VIEWS SKIP 需要 --bone")
        return 1
    from bone_geom import pick_armature
    arm = pick_armature(default=None)   # 第六轮：优先族内统一选骨架；它不含该骨时再按含骨扫
    if arm is None or bone not in arm.data.bones:
        arm = next((x for x in bpy.data.objects if x.type == "ARMATURE" and bone in x.data.bones), None)
    if arm is None:
        print("BONE_VIEWS SKIP 没有骨架含 " + bone)
        return 1
    pre = chain_prefix(bone)
    side = bone.split(".")[-1]
    chain = chain_members(arm, bone)
    if not chain:
        print("BONE_VIEWS SKIP 找不到链 " + pre)
        return 1

    part = o.get("part") or fc.pick_part("DEF-hand." + side, "arm_" + side)
    m = bpy.data.objects.get(part)
    if m is None or m.type != "MESH":
        print("BONE_VIEWS SKIP 找不到网格 " + str(part))
        return 2
    V = ps._co(m).astype(float)
    hand = hv._hand_verts(m, "DEF-hand." + side)
    c, n = hv.part_matrix(V[hand])
    p0 = world_seg(arm, chain[0])[0]        # 场景里 V 是世界坐标；骨端也统一到世界（bone_geom 唯一口径）
    p1 = world_seg(arm, chain[-1])[1]
    N, T, AX = frame(p1 - p0, n)

    # 骨笼：线框（替换原面），骨轴实体
    wire = m.copy()
    wire.data = m.data.copy()
    bpy.context.collection.objects.link(wire)
    mo = wire.modifiers.new("w", "WIREFRAME")
    mo.thickness = 0.0004
    mo.use_replace = True
    wmat = bpy.data.materials.new("bv_wire")
    wmat.diffuse_color = (0.55, 0.57, 0.6, 1)
    wire.data.materials.clear()
    wire.data.materials.append(wmat)

    bmat = bpy.data.materials.new("bv_bone")
    bmat.diffuse_color = (0.95, 0.45, 0.1, 1)
    proxies = []
    for b in chain:
        _h, _t = world_seg(arm, b)
        proxies.append(_cyl("bv_" + b.name, _h, _t, 0.0016, 0.0009, bmat))
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0022, location=_h)
        s = bpy.context.object
        s.name = "bvj_" + b.name
        s.data.materials.append(bmat)
        proxies.append(s)

    # 着色：heat＝链权重和（顶点平滑）；seg＝链内三节；dom＝整件主导骨（面块均匀，查串权重）
    me = m.data
    flat = mode in ("seg", "dom")
    ca = me.color_attributes.get("bv_heat")
    want = "CORNER" if flat else "POINT"
    if ca is None or ca.domain != want:
        if ca is not None:
            me.color_attributes.remove(ca)
        ca = me.color_attributes.new(name="bv_heat", type="FLOAT_COLOR", domain=want)
    stray = {}
    fam = [b for b in arm.data.bones
           if b.name.endswith("." + side) and (b.name.startswith("DEF-f")
                                              or b.name.startswith("DEF-thumb")
                                              or b.name.startswith("DEF-hand"))]
    gname = {m.vertex_groups[b.name].index: b.name for b in fam if b.name in m.vertex_groups}
    Vall = ps._co(m).astype(float)
    seg_of = {b.name: world_seg(arm, b) for b in fam}

    if mode == "heat":
        gi = [m.vertex_groups[b.name].index for b in chain if b.name in m.vertex_groups]
        for v in me.vertices:
            w = float(sum(g.weight for g in v.groups if g.group in gi))
            ca.data[v.index].color = lin(heat_rgba(w))
    else:
        order = [b.name for b in (chain if mode == "seg" else fam) if b.name in m.vertex_groups]
        colmap = {m.vertex_groups[nm].index:
                  (lin(seg_rgba(i)) if mode == "seg" else lin((0.72, 0.72, 0.72)))
                  for i, nm in enumerate(order)}
        names = [b.name for b in (chain if mode == "seg" else fam) if b.name in m.vertex_groups]
        # 顶点→主导骨（两次扫描 seek 代价 O(n·g)，属可接受的一次性）
        label = {}
        for v in me.vertices:
            g, best = None, -1.0
            for gg in v.groups:
                if gg.group in colmap and gg.weight > best:
                    g, best = gg.group, gg.weight
            label[v.index] = g
        bad = set()
        pair = {}
        if mode == "dom":
            # 串权重判据：只看「主导骨是指骨」的顶点，比较它到各指骨的几何距离——
            # 若最近的指骨不是它，说明被更远的指骨抢走（红块）。掌/腕不计，避免全手通红。
            fingers = [nm for nm in names
                       if (nm.startswith("DEF-thumb")
                           or (nm.startswith("DEF-f") and nm[5:6].isdigit()))]
            dmat = np.stack([dist_to_seg(Vall, *seg_of[nm]) for nm in fingers], axis=1)
            near = np.argmin(dmat, axis=1)
            for i, g in label.items():
                if g is None:
                    continue
                bn = gname[g]
                if bn not in fingers:
                    continue                      # 掌/腕不参与，先只看指骨互抢
                own = fingers.index(bn)
                marg = float(dmat[i, own] - dmat[i, near[i]])
                if near[i] != own and marg > cross_margin:
                    bad.add(i)
                    k = (bn, fingers[int(near[i])])
                    pair[k] = pair.get(k, 0) + 1
            stray = {k: v for k, v in pair.items()}
        # 面内取众数 → 整面同色，避免长三角形把色块拉成条纹
        for p in me.polygons:
            cnt, hit = {}, 0
            for vi in p.vertices:
                if vi in bad:
                    hit += 1
                g = label.get(vi)
                if g is not None:
                    cnt[g] = cnt.get(g, 0) + 1
            if hit > len(p.vertices) / 2:          # 过半才算这块面被抢走
                c = lin((0.95, 0.10, 0.10))
            elif cnt:
                c = colmap[max(cnt, key=cnt.get)]
            else:
                c = lin((0.86, 0.86, 0.86))
            for li in p.loop_indices:
                ca.data[li].color = c
    sc = bpy.context.scene
    cd = bpy.data.cameras.new("bv_cam")
    cam = bpy.data.objects.new("bv_cam", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cd.type = "ORTHO"
    chain_len = float(np.linalg.norm(p1 - p0))
    cd.ortho_scale = float(o.get("ortho", max(0.09, 2.4 * chain_len)))
    px = int(o.get("px", 1100))
    sc.render.resolution_x, sc.render.resolution_y = px, int(px * 0.8)
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.render_aa = "8"
    # 色彩管理会摊平饱和度，顶点色必须走 Standard（look 在 5.x 无 "None"，失败只丢 look）
    sc.view_settings.view_transform = "Standard"
    try:
        sc.view_settings.look = "None"
    except TypeError:
        pass
    sh = sc.display.shading
    sh.show_cavity = False
    sh.show_shadows = False
    others = [x for x in bpy.data.objects
              if x.type == "MESH" and x not in (m, wire)]
    for x in others:
        x.hide_render = True
    out = str(o.get("out", os.path.join(tempfile.gettempdir(), "bone_views")))
    os.makedirs(out, exist_ok=True)
    center = 0.5 * (p0 + p1)
    shots = {"cage": [], mode: []}
    for ch, dirs in (("cage", (N, T, AX)), (mode, (N, T, AX))):
        for i, d in enumerate(dirs):
            if ch == "cage":
                sh.light = "STUDIO"
                sh.color_type = "MATERIAL"
                sh.show_xray = True
                sh.xray_alpha = 0.35
                wire.hide_render = False
                me.color_attributes.active_color = None
            else:
                sh.light = "FLAT"
                sh.color_type = "VERTEX"
                sh.show_xray = False
                wire.hide_render = True
                me.color_attributes.active_color = ca
            for ob in proxies:
                if ob is not None:
                    ob.hide_render = (ch != "cage")
            loc = center + np.asarray(d) * 0.3
            from mathutils import Vector
            cam.location = Vector(loc)
            cam.rotation_euler = (Vector(center) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
            fp = os.path.join(out, "bv_%s_%s_%d.png" % (pre.replace(".", "_"), ch, i))
            sc.render.filepath = fp
            bpy.ops.render.render(write_still=True)
            shots[ch].append(fp)

    for ob in proxies:
        if ob is not None:
            bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.objects.remove(wire, do_unlink=True)
    sheets = {k: hv.contact_sheet(v, os.path.join(out, "bv_%s_%s_sheet.png"
                                                  % (pre.replace(".", "_"), k)))
              for k, v in shots.items()}
    res = {"bone": bone, "chain": [b.name for b in chain], "part": part,
           "mode": mode, "stray_tol_mm": stray_tol * 1000.0, "shots": shots,
           "sheets": sheets}
    if stray:
        res["cross"] = {"%s->%s" % k: v for k, v in stray.items()}
        res["cross_margin_mm"] = cross_margin * 1000.0
        res["cross_total"] = sum(stray.values())
    print("BONE_VIEWS " + bone + "｜链 " + "/".join(res["chain"]) + "｜sheet "
          + ", ".join(os.path.basename(v) for v in sheets.values() if v))
    jp = o.get("json")
    if jp:
        write_json(jp, res, indent=1)
        print("BONE_VIEWS json -> " + jp)
    return 0


if __name__ == "__main__":
    from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
    raise SystemExit(emit_rc(main() or 0))
