"""wshort_avg：只对「短边」两端做权重平均（Jacobi 收缩），压低短边的相对应变。

为什么需要它：`neighbor_scan` 量到左腿残差那条边 l0=2.19mm，两端 foot 权重差 0.077，
绝对只 1.20mm，相对却是 54.8%。补线把长边切成短边后，绝对毫米减半而百分比不动；
短边两端的顶点在空间上只差 2mm，权重本就该几乎相等。本支只在 l0 < TH 的边上做平均
（平均是收缩算子，不会像投影式那样发散），迭代 N 遍后按顶点恢复这几根骨的总量。
用法：blender -b --factory-startup -P wshort_avg.py -- <blend> <out.blend>
       --side L|R --th 4.0 --passes 8 [--zmax 260] [--bones ...]
"""
import json
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]


def opt(name, default):
    if name not in argv:
        return default
    i = argv.index(name) + 1
    return type(default)(argv[i]) if i < len(argv) else default


SIDE = opt("--side", "L")
TH = opt("--th", 4.0)
PASSES = opt("--passes", 8)
ZMAX = opt("--zmax", 260.0)
DAMP = opt("--damp", 0.5)
BONES = [b for b in opt("--bones", "").split(",") if b] or [f"DEF-foot.{SIDE}", f"DEF-shin.{SIDE}", f"DEF-toe.{SIDE}"]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False
mesh = max(ms, key=lambda m: sum(1 for g in m.vertex_groups if g.name in BONES))
me = mesh.data
mz = mesh.matrix_world
co = np.array([(mz @ v.co)[:] for v in me.vertices], dtype=np.float64) * 1000.0
order = [b for b in BONES if mesh.vertex_groups.get(b)]
W = np.zeros((len(me.vertices), len(order)))
for j, b in enumerate(order):
    gi = mesh.vertex_groups[b].index
    for v in me.vertices:
        for gr in v.groups:
            if gr.group == gi:
                W[v.index, j] = gr.weight
xs, zs = co[:, 0], co[:, 2]
gi_foot = mesh.vertex_groups[f"DEF-foot.{SIDE}"].index
fv = [v.index for v in me.vertices if any(gr.group == gi_foot and gr.weight > 0.5 for gr in v.groups)]
xsign = float(np.sign(sum(np.sign(xs[i]) for i in fv)) or 1.0)
sel_v = ((xs * xsign) > 0) & (zs <= ZMAX)
eidx = np.array([list(e.vertices) for e in me.edges], dtype=np.int64)
l0 = np.linalg.norm(co[eidx[:, 0]] - co[eidx[:, 1]], axis=1)
short = (l0 < TH) & sel_v[eidx[:, 0]] & sel_v[eidx[:, 1]]
E = eidx[short]
S0 = W.sum(axis=1).copy()
dw0 = float(np.abs(W[E[:, 0]] - W[E[:, 1]]).max()) if len(E) else 0.0
for _ in range(int(PASSES)):
    d = W[E[:, 0]] - W[E[:, 1]]
    adj = -d / 2.0 * DAMP
    np.add.at(W, E[:, 0], adj)
    np.add.at(W, E[:, 1], -adj)
    np.clip(W, 0.0, None, out=W)
    tot = W.sum(axis=1)
    ok = sel_v & (tot > 1e-9)
    W[ok] *= (S0[ok] / tot[ok])[:, None]
dw1 = float(np.abs(W[E[:, 0]] - W[E[:, 1]]).max()) if len(E) else 0.0
for j, b in enumerate(order):
    g = mesh.vertex_groups[b]
    idxs = np.where(sel_v)[0].tolist()
    g.remove(idxs)
    for i in idxs:
        if W[i, j] > 1e-6:
            g.add([int(i)], float(W[i, j]), 'REPLACE')
print("WSHORT", json.dumps({"side": SIDE, "th_mm": TH, "passes": PASSES, "damp": DAMP,
                            "short_edges": int(short.sum()), "dw_short_before": round(dw0, 4),
                            "dw_short_after": round(dw1, 4), "bones": order}))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
