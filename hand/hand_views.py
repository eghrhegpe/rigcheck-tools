# -*- coding: utf-8 -*-
"""hand_views.py — 手部取景与分指构造：不挑机位、不靠看图猜

    blender -b asset.blend -P _rigcheck/hand_views.py -- \
        [--side both|L|R] [--mode wire,part,geo,sil] [--azimuths 8] \
        [--out shots_dir] [--json o.json] [--part arm_L]

为什么要有（2026-12-10，ADR §二十.65 十九补五之后）：
  只用剪影判指头数量把 6 指看成 4 指（相邻指在投影上重叠）；只用 cavity 会把 2mm 的
  浅缝画成深黑线。取景与判读这两件事都被证明会骗人，所以这里把可复算的部分全部自动化：

  1. 相机方向不手搓：`n` = 手部顶点协方差最小特征向量（掌面法线），`arm_dir` = 骨架方向，
     绕 `n` 每 360/azimuths 度环拍——机位由几何算出来，不由人估。
  2. 四种渲染通道，每种只回答一个问题：
       sil  平面剪影（整体轮廓、有没有缺指）
       wire Wireframe 叠加（指缝到底断开没有，面片是否跨过缝）
       geo  测地染色（从腕到指尖的距离色带，看每根指是不是独立脊）
       part 测地 Voronoi 分区（每个手部顶点归最近指尖，数色块=数指，与视角无关）
  3. 分区数、每区顶点数、指尖两两间距、独立段长写进 JSON，作为数字判据；
     图片只做人眼复核，不承担计数。

口径边界：分区数 = 指尖候选数 × Voronoi 归属，**不是**解剖学意义上的手指——手还没成形
（刀片手）或指尖大片粘连时，分区数仍然可能等于候选数，必须配合 `--mode wire` 的缝看。
"""
import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))

MODES = ("sil", "wire", "geo", "part")
COLORS = [(0.95, 0.25, 0.2), (0.2, 0.75, 0.25), (0.25, 0.45, 0.95), (0.95, 0.8, 0.2),
          (0.85, 0.3, 0.85), (0.2, 0.85, 0.85), (0.6, 0.45, 1.0), (1.0, 0.55, 0.2)]
NOT_HAND = (0.55, 0.55, 0.55)


def part_matrix(V):
    """手部顶点 PCA：返回 (中心, 法线 n)。手在场景里通常是斜的，世界 -Y 不是掌面法线
    （koharu 实测 n=(0.33,-0.46,0.82)，按 -Y 拍出来是近侧边视角）。"""
    c = V.mean(axis=0)
    w, vec = np.linalg.eigh(np.cov((V - c).T))
    n = vec[:, 0]
    return c, n / (np.linalg.norm(n) + 1e-12)


def azimuths(n, base, k=8):
    """绕法线 n 的 k 个环拍方向：base 先投影到 n 的正交补，再按 Rodrigues 旋转。"""
    b = np.asarray(base) - np.dot(base, n) * n
    b = b / (np.linalg.norm(b) + 1e-12)
    t = np.cross(n, b)
    out = []
    for i in range(int(k)):
        a = 2.0 * math.pi * i / int(k)
        out.append(math.cos(a) * b + math.sin(a) * t + 0.75 * n)
    return [v / np.linalg.norm(v) for v in out]


def counts_from_partition(own, hand_mask, tips):
    """Voronoi 分区 → 每区顶点数（纯函数，可单测）。"""
    out = []
    for k in range(len(tips)):
        out.append(int(np.sum((own == k) & hand_mask)))
    return out


def contact_sheet(paths, out_png, cols=4):
    """把多张渲染图拼成一张 sheet。Blender 自带 python 没有 PIL，用 bpy image 像素缓冲拼。

    注意 Blender 图像像素是**自下而上**存的，所以第 i 张图要放在倒数第 (i//cols) 行。
    """
    paths = [p for p in paths if p and os.path.exists(p)]
    if not paths:
        return ""
    ims = [bpy.data.images.load(p) for p in paths]
    w, h = ims[0].size
    colsn = min(int(cols), len(ims))
    rows = int(math.ceil(len(ims) / float(colsn)))
    W, H = w * colsn, h * rows
    buf = np.zeros((H, W, 4), dtype=np.float32)
    buf[:, :, 3] = 1.0
    for i, im in enumerate(ims):
        px = np.array(im.pixels[:], dtype=np.float32).reshape(im.size[1], im.size[0], 4)
        r = rows - 1 - i // colsn
        c = i % colsn
        buf[r * h:(r + 1) * h, c * w:(c + 1) * w] = px
        bpy.data.images.remove(im)
    sheet = bpy.data.images.new("hv_sheet", W, H, alpha=False)
    sheet.pixels = buf.ravel()
    sheet.filepath_raw = out_png
    sheet.file_format = "PNG"
    sheet.save()
    bpy.data.images.remove(sheet)
    return out_png


# —— 以下需要 bpy ——
from core.eval import world_co32 as _co
from proc_io import write_json  # noqa: E402


def _hand_verts(m, bone):
    gi = next((g.index for g in m.vertex_groups if g.name == bone), None)
    if gi is None:
        return []
    return [v.index for v in m.data.vertices
            if any(g.group == gi and g.weight > 0.2 for g in v.groups)]


def geodesic_partition(V, E, hand, tips):
    """对每个指尖跑一次手内 Dijkstra，顶点归最近指尖（测地 Voronoi）。"""
    import heapq
    adj = {}
    for a, b in E:
        L = float(np.linalg.norm(V[a] - V[b]))
        adj.setdefault(int(a), []).append((int(b), L))
        adj.setdefault(int(b), []).append((int(a), L))
    hs = set(int(i) for i in hand)
    D = np.full((len(tips), len(V)), 1e9)
    for k, t in enumerate(tips):
        d = D[k]
        d[t] = 0.0
        h = [(0.0, int(t))]
        while h:
            du, u = heapq.heappop(h)
            if du > d[u] + 1e-12:
                continue
            for w, l in adj.get(u, ()):
                if w not in hs:
                    continue
                nd = du + l
                if nd < d[w] - 1e-12:
                    d[w] = nd
                    heapq.heappush(h, (nd, w))
    return np.argmin(D, axis=0), D


def render_side(side, part=None, modes=MODES, az=8, out_dir="", ortho=0.13, px=(1100, 800),
                merge=0.018, merge_mode="dist"):
    from hand import hand_finger_count as fc
    from tools.geometry import saliency as sl
    bone = "DEF-hand." + side
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE" and bone in o.data.bones), None)
    if arm is None:
        return {"side": side, "skip": "无 %s" % bone}
    pn = part or fc.pick_part(bone, "arm_" + side)
    m = bpy.data.objects[pn]
    V = _co(m)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges])
    hand = _hand_verts(m, bone)
    if not hand:
        return {"side": side, "skip": "%s 无手部权重" % pn}
    r = fc.count_side(side, pn, bone, merge, merge_mode=merge_mode)
    tips = [int(np.argmin(np.linalg.norm(V - np.array(p), axis=1))) for _d, p in r["points"]]
    own, D = geodesic_partition(V, E, hand, tips)
    c, n = part_matrix(V[hand])
    bdir = np.array(arm.matrix_world.to_3x3() @ (arm.data.bones[bone].tail_local
                                                 - arm.data.bones[bone].head_local))
    bdir = bdir / (np.linalg.norm(bdir) + 1e-12)

    # 顶点色：测地（geo）与分区（part）各一套，互不覆盖
    me = m.data
    cmap = [(0.05, 0.1, 0.5), (0.0, 0.5, 0.9), (0.1, 0.85, 0.4), (1.0, 0.85, 0.0), (1.0, 0.25, 0.1)]
    seeds, _c = sl.seeds_by_component(V, E, np.array((arm.matrix_world @ arm.data.bones[bone].head_local)[:]))
    d, _p = sl.field(V, E, seeds)
    hand_set = set(hand)
    hd = [d[i] for i in hand if d[i] < 1e8]
    dmax = max(hd + [1e-9])
    geo = me.color_attributes.get("hv_geo") or me.color_attributes.new(name="hv_geo", type="FLOAT_COLOR", domain="POINT")
    prt = me.color_attributes.get("hv_part") or me.color_attributes.new(name="hv_part", type="FLOAT_COLOR", domain="POINT")
    for i in range(len(me.vertices)):
        if i not in hand_set:
            geo.data[i].color = (*NOT_HAND, 1.0)
            prt.data[i].color = (*NOT_HAND, 1.0)
            continue
        t = min(max(float(d[i]) / dmax, 0.0), 1.0) * (len(cmap) - 1)
        k = int(t); f = t - k
        a, b = cmap[k], cmap[min(k + 1, len(cmap) - 1)]
        geo.data[i].color = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f, 1.0)
        cc = COLORS[int(own[i]) % len(COLORS)]
        prt.data[i].color = (cc[0], cc[1], cc[2], 1.0)

    # wireframe 副本（渲染后删除）
    wf = None
    if "wire" in modes:
        wf = m.copy(); wf.data = m.data.copy()
        bpy.context.collection.objects.link(wf)
        mo = wf.modifiers.new("w", "WIREFRAME")
        mo.thickness = 0.00055
        mo.use_boundary = True
        wf.matrix_world = m.matrix_world
        mat = bpy.data.materials.new("hv_wire")
        mat.diffuse_color = (0.05, 0.05, 0.06, 1)
        wf.data.materials.clear(); wf.data.materials.append(mat)

    sc = bpy.context.scene
    cd = bpy.data.cameras.new("hv_cam")
    cam = bpy.data.objects.new("hv_cam", cd)
    sc.collection.objects.link(cam); sc.camera = cam
    cd.type = "ORTHO"; cd.ortho_scale = ortho
    sc.render.resolution_x, sc.render.resolution_y = px
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.show_cavity = False           # cavity 会把 2mm 浅缝画成深黑线
    sh.show_shadows = False
    os.makedirs(out_dir, exist_ok=True)
    paths = {}
    dirs = azimuths(n, -bdir, az)    # 从指尖侧绕一圈
    for mode in modes:
        paths[mode] = []
        for i, dv in enumerate(dirs):
            sh.light = "FLAT" if mode in ("sil", "part", "geo") else "STUDIO"
            sh.color_type = {"sil": "SINGLE", "wire": "MATERIAL", "geo": "VERTEX", "part": "VERTEX"}[mode]
            sh.single_color = (0.74, 0.74, 0.74)
            me.color_attributes.active_color = geo if mode == "geo" else prt
            if wf is not None:
                wf.hide_render = (mode != "wire")
            loc = c + np.asarray(dv) * 0.32
            from mathutils import Vector
            cam.location = Vector(loc)
            cam.rotation_euler = (Vector(c) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
            fp = os.path.join(out_dir, "hand_%s_%s_%02d.png" % (side, mode, i))
            sc.render.filepath = fp
            bpy.ops.render.render(write_still=True)
            paths[mode].append(fp)

    if wf is not None:
        bpy.data.objects.remove(wf, do_unlink=True)

    reach = D.min(axis=0) < 1e8          # 测地不可达的顶点不能被算进任何分区（否则会虚增首个指尖）
    res = {"side": side, "part": pn, "bone": bone,
           "tips": len(tips), "part_verts": counts_from_partition(own, np.isin(np.arange(len(V)), hand) & reach, tips),
           "normal": [round(float(x), 3) for x in n],
           "shots": paths}
    res["sheets"] = {k: contact_sheet(v, os.path.join(out_dir, "hand_%s_%s_sheet.png" % (side, k),))
                     for k, v in paths.items()}
    return res


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    sides = ["L", "R"] if str(o.get("side", "both")).lower() in ("both", "lr") else \
        [str(o.get("side", "R")).upper()[:1]]
    modes = [x.strip() for x in str(o.get("mode", "wire,part")).split(",") if x.strip() in MODES] or ["wire", "part"]
    az = int(o.get("azimuths", 8))
    out = str(o.get("out", "/tmp/hand_views"))
    ortho = float(o.get("ortho", 0.13))
    res = [render_side(s, o.get("part") if s == "L" else o.get("part-r"), modes, az, out, ortho,
                       merge=float(o.get("merge", 0.018)),
                       merge_mode=str(o.get("merge-mode", "ratio")).lower())
           for s in sides]
    for r in res:
        if r.get("skip"):
            print("HAND %s SKIP %s" % (r["side"], r["skip"]))
            continue
        print("HAND %s %s｜指尖 %d｜分区顶点 %s｜sheet %s"
              % (r["side"], r["part"], r["tips"], r["part_verts"],
                 ", ".join(os.path.basename(v) for v in r["sheets"].values() if v)))
    jp = o.get("json")
    if jp:
        write_json(jp, res, indent=1)
        print("HAND json -> %s" % jp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
