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
import json
import os
import sys

import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def chain_prefix(bone):
    """`DEF-f3.03.R` → `DEF-f3`；`DEF-thumb.02.L` → `DEF-thumb`。"""
    parts = bone.split(".")
    if len(parts) >= 3 and parts[-1] in ("L", "R"):
        return ".".join(parts[:-2])
    return parts[0]


def frame(axis, n):
    """三视图基：给指链轴与掌面法线，返回 (n, t, axis) 三个已归一化的方向。"""
    axis = np.asarray(axis, float)
    axis = axis / (np.linalg.norm(axis) + 1e-12)
    n = np.asarray(n, float)
    n = n - np.dot(n, axis) * axis
    n = n / (np.linalg.norm(n) + 1e-12)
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
    import hand_views as hv
    import finger_count as fc
    import pose_sweep as ps

    bone = str(o.get("bone", ""))
    if not bone:
        print("BONE_VIEWS SKIP 需要 --bone")
        return 1
    arm = next((x for x in bpy.data.objects if x.type == "ARMATURE" and bone in x.data.bones), None)
    if arm is None:
        print("BONE_VIEWS SKIP 没有骨架含 " + bone)
        return 1
    pre = chain_prefix(bone)
    side = bone.split(".")[-1]
    chain = [b for b in arm.data.bones if b.name.startswith(pre + ".")]
    chain.sort(key=lambda b: b.name)
    if not chain:
        print("BONE_VIEWS SKIP 找不到链 " + pre)
        return 1

    part = o.get("part") or fc.pick_part("DEF-hand." + side, "arm_" + side)
    m = bpy.data.objects[part]
    V = ps._co(m).astype(float)
    hand = hv._hand_verts(m, "DEF-hand." + side)
    c, n = hv.part_matrix(V[hand])
    p0 = np.array(chain[0].head_local, float)
    p1 = np.array(chain[-1].tail_local, float)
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
        _h = np.array(b.head_local, float)
        _t = np.array(b.tail_local, float)
        proxies.append(_cyl("bv_" + b.name, _h, _t, 0.0016, 0.0009, bmat))
        bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0022, location=b.head_local)
        s = bpy.context.object
        s.name = "bvj_" + b.name
        s.data.materials.append(bmat)
        proxies.append(s)

    # 权重热图：该链全部骨的权重和
    gi = [m.vertex_groups[b.name].index for b in chain if b.name in m.vertex_groups]
    me = m.data
    ca = me.color_attributes.get("bv_heat") or me.color_attributes.new(
        name="bv_heat", type="FLOAT_COLOR", domain="POINT")
    for v in me.vertices:
        w = float(sum(g.weight for g in v.groups if g.group in gi))
        ca.data[v.index].color = heat_rgba(w)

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
    sh = sc.display.shading
    sh.show_cavity = False
    sh.show_shadows = False
    out = str(o.get("out", "/tmp/bone_views"))
    os.makedirs(out, exist_ok=True)
    center = 0.5 * (p0 + p1)
    shots = {"cage": [], "heat": []}
    for ch, dirs in (("cage", (N, T, AX)), ("heat", (N, T, AX))):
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
           "shots": shots, "sheets": sheets}
    print("BONE_VIEWS " + bone + "｜链 " + "/".join(res["chain"]) + "｜sheet "
          + ", ".join(os.path.basename(v) for v in sheets.values() if v))
    jp = o.get("json")
    if jp:
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("BONE_VIEWS json -> " + jp)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
