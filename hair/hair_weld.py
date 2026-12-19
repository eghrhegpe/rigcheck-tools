# -*- coding: utf-8 -*-
"""hair_weld.py — 把「按片切开后复制顶点」的发件焊回连续皮（绑定前处理）

为什么：`shell_weld_probe` 实测莲发件 7707 个边界顶点里 7592（98.5%）在**其他壳上
有 0.0000mm 的精确配点**——813 个壳本来就是一张皮被切开、顶点被复制。不焊的话，
每一片的权重只能各算各的，骨一转身，切口两侧权重不同 → 缝张开（露缝/尖刺），
这是权重治不了的（权重只能让两侧尽量一致，不能保证相等）。

焊完的效果：壳数 813 → 1，边界边 7707 → ~221，位移 0（纯合并，不改形状）。
贴图不受影响：UV 按 loop 存，缝两侧仍各用各的 UV/纹素，只是几何不再裂开。

用法:
  blender -b --factory-startup in.blend -P hair_weld.py -- <obj> [阈值mm] [out.blend]
默认阈值 0.10mm；只焊指定件，其余件原样保存。
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import bmesh
from collections import defaultdict

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
name = argv[0] if argv else "tripo_part_0"
th = (float(argv[1]) if len(argv) > 1 else 0.10) / 1000.0
out = argv[2] if len(argv) > 2 else None
sharp_deg = float(os.environ.get("SHARP_DEG", "0"))   # >0 = 焊后按二面角恢复硬边（不设就全平滑，会糊）

ob = bpy.data.objects[name]
me = ob.data

# 焊前先按位置把权重平均出来（2026-12-11）：`remove_doubles` 只保留其中一个顶点的数据，
# 而莲实测 39.5% 的焊点两侧主导骨不同 → 硬台阶变剪切，看起来「顶点跑位」。
AVG_W = os.environ.get("AVG_WEIGHTS", "1") not in ("0", "false", "off")
gnames = [g.name for g in ob.vertex_groups]
avg_w = {}
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
n0 = len(bm.verts)
MERGE = os.environ.get("MERGE", "1") not in ("0", "false", "off")
# 先在 bmesh 里做真实焊接簇映射，权重平均与 remove_doubles 用同一份簇，避免
# 「量化分桶 ≠ 欧氏距离焊接」导致焊了没平均 / 平均了没焊（2026-12-19 审查 P0）。
weld_clusters = {}
if MERGE and AVG_W:
    import math
    grid = defaultdict(list)
    cell = th
    for v in bm.verts:
        grid[(math.floor(v.co.x / cell), math.floor(v.co.y / cell), math.floor(v.co.z / cell))].append(v)
    seen = set()
    for v in bm.verts:
        if v.index in seen:
            continue
        cx, cy, cz = (math.floor(v.co[k] / cell) for k in range(3))
        nbrs = []
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    nbrs.extend(grid.get((cx + dx, cy + dy, cz + dz), ()))
        cluster = [w for w in nbrs if (v.co - w.co).length <= th]
        if len(cluster) < 2:
            continue
        rep = min(w.index for w in cluster)
        for w in cluster:
            weld_clusters[w.index] = rep
            seen.add(w.index)
if AVG_W:
    groups_by_rep = defaultdict(list)
    for idx, rep in weld_clusters.items():
        groups_by_rep[rep].append(idx)
    for rep, idxs in groups_by_rep.items():
        if len(idxs) < 2:
            continue
        acc = defaultdict(float)
        for i in idxs:
            for g in me.vertices[i].groups:
                if g.weight > 0:
                    acc[gnames[g.group]] += g.weight
        avg_w[rep] = {n: w / len(idxs) for n, w in acc.items()}
        # 焊接前直接把平均权重写进簇内所有顶点，焊接后存活顶点自动带上平均权重，
        # 不依赖焊接后索引与代表顶点对齐（审查 P0：统一焊接簇与权重平均簇）
        for nm, val in avg_w[rep].items():
            vg = ob.vertex_groups.get(nm)
            if vg:
                vg.add(idxs, val, 'REPLACE')
if MERGE:
    bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=th)
if sharp_deg > 0:
    # 焊接把切口两侧的分裂法线并成一个顶点：不补硬边，发绺会「化掉」（2026-12-11 实测）
    import math
    thr = math.radians(sharp_deg)
    for f in bm.faces:
        f.smooth = True
    n_sharp = 0
    for e in bm.edges:
        if len(e.link_faces) == 2:
            try:
                e.smooth = not (e.calc_face_angle() > thr)
            except ValueError:
                e.smooth = True
            if not e.smooth:
                n_sharp += 1
    print("HAIRWELD_SHARP deg=%.0f edges=%d" % (sharp_deg, n_sharp))
bm.to_mesh(me)
bm.free()
me.update()

if AVG_W and avg_w:
    n_fix = sum(len(v) for v in groups_by_rep.values())
    print("HAIRWELD_WEIGHTS averaged_on %d verts" % n_fix)

print("HAIRWELD %s verts %d -> %d  merged=%s  groups %d"
      % (name, n0, len(me.vertices), MERGE, len(ob.vertex_groups)))
if out:
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("HAIRWELD_SAVED %s" % out)
