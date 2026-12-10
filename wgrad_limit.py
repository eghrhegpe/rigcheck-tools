"""wgrad_limit：按边长限幅权重的空间梯度（Lipshitz 投影）。

为什么需要它：`densify_band`/`densify_strain` 只把「绝对毫米」按边长同比切小，
相对应变（inc/l0）几乎不变——补线前后同一条位置 54.1% → 54.8%。真正决定折痕软硬的是
相邻顶点的权重差 dw 与边长 l0 的比值。本支对带内每条边的每个腿骨权重做
|w_a - w_b| <= G * l0 的投影（G 单位 1/mm），迭代若干轮后按顶点重归一。

用法：blender -b --factory-startup -P wgrad_limit.py -- <blend> <out.blend>
       --side L|R --g 0.012 --passes 6 [--zmax 260] [--bones DEF-foot.L,DEF-shin.L,DEF-toe.L]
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
G = opt("--g", 0.012)
PASSES = opt("--passes", 6)
ZMAX = opt("--zmax", 260.0)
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
gi = {b: mesh.vertex_groups[b].index for b in BONES if mesh.vertex_groups.get(b)}
nv = len(me.vertices)
W = np.zeros((nv, len(gi)), dtype=np.float64)
order = list(gi.keys())
for j, b in enumerate(order):
    gidx = gi[b]
    for v in me.vertices:
        for gr in v.groups:
            if gr.group == gidx:
                W[v.index, j] = gr.weight
xs, zs = co[:, 0], co[:, 2]
gi_foot = mesh.vertex_groups[f"DEF-foot.{SIDE}"].index
fv = [v.index for v in me.vertices if any(gr.group == gi_foot and gr.weight > 0.5 for gr in v.groups)]
xsign = float(np.sign(sum(np.sign(xs[i]) for i in fv)) or 1.0)
sel_v = ((xs * xsign) > 0) & (zs <= ZMAX)
eidx = np.array([list(e.vertices) for e in me.edges], dtype=np.int64)
keep = sel_v[eidx[:, 0]] & sel_v[eidx[:, 1]]
E = eidx[keep]
l0 = np.linalg.norm(co[E[:, 0]] - co[E[:, 1]], axis=1)
cap = G * l0                       # 允许的最大权重差

S0 = W.sum(axis=1).copy()          # 这 3 根骨各自的总量，投影时守恒（别把别的骨组挤掉）
DAMP = 0.6
before_max = 0.0
for _ in range(PASSES):
    d = W[E[:, 0]] - W[E[:, 1]]    # (ne, nb)
    over = np.abs(d) - cap[:, None]
    adj = np.where(over > 0, np.sign(d) * over / 2.0 * DAMP, 0.0)
    np.add.at(W, E[:, 0], -adj)
    np.add.at(W, E[:, 1], +adj)
    np.clip(W, 0.0, None, out=W)
    tot = W.sum(axis=1)
    ok = sel_v & (tot > 1e-9)
    W[ok] *= (S0[ok] / tot[ok])[:, None]     # 恢复每顶点这 3 根骨的总量
    before_max = float(np.abs(W[E[:, 0]] - W[E[:, 1]]).max())

for j, b in enumerate(order):
    g = mesh.vertex_groups[b]
    idxs = np.where(sel_v)[0]
    g.remove(idxs.tolist())
    for i in idxs:
        w = W[i, j]
        if w > 1e-6:
            g.add([int(i)], float(w), 'REPLACE')
print("WGRAD", json.dumps({"mesh": mesh.name, "side": SIDE, "g": G, "passes": PASSES,
                           "edges": int(keep.sum()), "max_dw": round(before_max, 4),
                           "bones": order}))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
