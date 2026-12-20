"""weight_short_edge_align.py — 短边权重对齐：把"两端都只受同两根骨影响、但权重跳变"的短边抹成均值。

膝带那版（§二十.190）只做膝；这里泛化成按骨对处理，用来修腰线（hips/spine）
那种 2–2.5mm 微边上的权重硬跳变 —— 它会让弯腰 45° 报 2.36×、侧倾 25° 报 2.08×。

用法：
  blender -b --factory-startup -P tools/weight/weight_short_edge_align.py -- <in> <out> \
    --bones DEF-hips,DEF-spine --th 3.0 --passes 8 [--zmin 0.50 --zmax 0.72]
"""
import bpy, sys, json
import os
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_index_map, group_name_map  # noqa: E402
from core.mesh_scan import mesh_edges  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402

a = _argv()
src, dst = a[0], a[1]
opts = {}
for i in range(2, len(a) - 1, 2):
    opts[a[i].lstrip("-")] = a[i + 1]
BONES = [b for b in opts.get("bones", "DEF-hips,DEF-spine").split(",") if b]
TH = float(opts.get("th", 3.0))
PASSES = int(opts.get("passes", 8))
ZMIN = float(opts.get("zmin", -1.0))
ZMAX = float(opts.get("zmax", 9.0))

bpy.ops.wm.open_mainfile(filepath=src)
mesh = pick_biggest_mesh([o for o in bpy.data.objects if o.type == 'MESH'])
me = mesh.data
co = np.array([v.co[:] for v in me.vertices])
gidx = group_index_map(mesh)
gi = group_name_map(mesh)
bidx = [gidx[b] for b in BONES if b in gidx]

# 每个顶点在这两根骨上的权重
W = np.zeros((len(co), len(bidx)))
for i, v in enumerate(me.vertices):
    for g in v.groups:
        if g.group in bidx:
            W[i, bidx.index(g.group)] = g.weight

E = mesh_edges(me)
L0 = np.linalg.norm(co[E[:, 0]] - co[E[:, 1]], axis=1)
zmid = 0.5 * (co[E[:, 0], 2] + co[E[:, 1], 2])
# 两端都必须"只被这两根骨影响"（在这两根上的权重和 ≥ 0.98），且落在 z 窗口内
ws = W.sum(1)
elig = ws >= 0.98
sel = (L0 < TH / 1000.0) & elig[E[:, 0]] & elig[E[:, 1]] & (zmid > ZMIN) & (zmid < ZMAX)
ei = np.where(sel)[0]
print("SHORTEDGE edges=%d (of %d) L0=[%.2f,%.2f]mm" % (
    len(ei), len(E), L0[ei].min() * 1000 if len(ei) else 0, L0[ei].max() * 1000 if len(ei) else 0))

dw_before = float(np.abs(W[E[ei, 0]] - W[E[ei, 1]]).max()) if len(ei) else 0.0
for _ in range(PASSES):
    Wn = W.copy()
    m0, m1 = W[E[ei, 0]], W[E[ei, 1]]
    avg = 0.5 * (m0 + m1)
    np.add.at(Wn, E[ei, 0], avg - m0)
    np.add.at(Wn, E[ei, 1], avg - m1)
    cnt = np.zeros(len(W))
    np.add.at(cnt, E[ei, 0], 1)
    np.add.at(cnt, E[ei, 1], 1)
    m = cnt > 0
    W[m] = Wn[m] / np.maximum(cnt[m], 1)[:, None] * 1.0 + W[m] * 0.0
    # 归一到原总量，避免把权重做大
    W[m] = W[m] / np.maximum(W[m].sum(1, keepdims=True), 1e-9) * ws[m][:, None]

dw_after = float(np.abs(W[E[ei, 0]] - W[E[ei, 1]]).max()) if len(ei) else 0.0

touched = np.where(ws >= 0.98)[0]
for j, b in enumerate(BONES):
    vg = mesh.vertex_groups.get(b)
    if vg is None:
        continue
    ids = [int(i) for i in touched if W[i, j] > 1e-4]
    vg.remove([int(i) for i in touched])
    for i in ids:
        vg.add([i], float(W[i, j]), 'REPLACE')
bpy.context.view_layer.update()
print("SHORTEDGE", json.dumps({"bones": BONES, "th_mm": TH, "passes": PASSES,
      "edges": int(len(ei)), "dw_before": round(dw_before, 3), "dw_after": round(dw_after, 3)}))
bpy.ops.wm.save_as_mainfile(filepath=dst)
