"""weight_short_avg.py — 只对「短边」两端做权重平均（Jacobi 收缩），压低短边的相对应变。

为什么需要它：`neighbor_scan` 量到左腿残差那条边 l0=2.19mm，两端 foot 权重差 0.077，
绝对只 1.20mm，相对却是 54.8%。补线把长边切成短边后，绝对毫米减半而百分比不动；
短边两端的顶点在空间上只差 2mm，权重本就该几乎相等。本支只在 l0 < TH 的边上做平均
（平均是收缩算子，不会像投影式那样发散），迭代 N 遍后按顶点恢复这几根骨的总量。
用法：blender -b --factory-startup -P tools/weight/weight_short_avg.py -- <blend> <out.blend>
       --side L|R --th 4.0 --passes 8 [--zmax 260] [--bones ...]
"""
import json
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.weight import weight_matrix
from core.weight_scene import load_weight_mesh  # noqa: E402  （唯一实现：core/weight.py）
from core.mesh_scan import mesh_edges  # noqa: E402

argv = _argv()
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
mesh, me, co, order, W, xs, zs, xsign = load_weight_mesh(SRC, opt, SIDE)
sel_v = ((xs * xsign) > 0) & (zs <= ZMAX)
eidx = mesh_edges(me)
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
