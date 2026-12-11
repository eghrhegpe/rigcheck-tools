"""wsmooth_band：在指定「z 带 + 侧别」的顶点上做局部权重平滑（邻接环扩展 R 层）。

用于验证「最差接缝边的单点权重台阶」是否可以靠局部平滑削掉。
种子：x 符号匹配且 z ∈ [zmin, zmax]，再向外 BFS R 层。平滑核：自身 50% + 邻点均值 50%，k 次，最后一次归一。
用法：blender -b --factory-startup -P wsmooth_band.py -- <blend> <out.blend> --zmin 90 --zmax 130 --side R [--rings 2] [--iters 2]
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core import cli
import json
import sys

import bpy
import numpy as np
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
opt = cli.opt_in(argv)
ZMIN = opt("--zmin", 90.0)
ZMAX = opt("--zmax", 130.0)
SIDE = opt("--side", "R")
RINGS = opt("--rings", 2)
ITERS = opt("--iters", 2)

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False

meshes = [o for o in bpy.data.objects if o.type == 'MESH'
          and any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers)]
best, best_n = None, -1
for m in meshes:
    gi = {g.name: g.index for g in m.vertex_groups}
    names = {f"DEF-foot.{SIDE}", f"DEF-shin.{SIDE}"}
    if not (names & set(gi)):
        continue
    idx = {gi[n] for n in names if n in gi}
    cnt = sum(1 for v in m.data.vertices if sum(g.weight for g in v.groups if g.group in idx) > 0.5)
    if cnt > best_n:
        best, best_n = m, cnt
mesh = best
vg = {g.name: g.index for g in mesh.vertex_groups}
mz = arm.matrix_world
P = np.array([(mz @ v.co)[:] for v in mesh.data.vertices]) * 1000.0
sign = 1 if SIDE == "L" else -1
# 侧别用「脚骨权重所在侧的 x 符号」自判，避免写死
fi = vg.get(f"DEF-foot.{SIDE}")
fv = [v.index for v in mesh.data.vertices if fi is not None and any(g.group == fi and g.weight > 0.5 for g in v.groups)]
xpos = P[fv, 0].mean() if fv else 0.0
sign = 1 if xpos > 0 else -1
if "--xsign" in argv:
    sign = int(argv[argv.index("--xsign") + 1])
seed = [i for i in range(len(P)) if P[i, 0] * sign > 0 and ZMIN <= P[i, 2] <= ZMAX]
adj = {}
for e in mesh.data.edges:
    a, b = int(e.vertices[0]), int(e.vertices[1])
    adj.setdefault(a, set()).add(b)
    adj.setdefault(b, set()).add(a)
ball = set(seed)
front = set(seed)
for _ in range(RINGS):
    nxt = set()
    for v in front:
        nxt |= adj.get(v, set())
    ball |= nxt
    front = nxt
W = {vi: {g.group: g.weight for g in mesh.data.vertices[vi].groups if g.weight > 0} for vi in ball}
before = {vi: dict(W[vi]) for vi in ball}
for _ in range(ITERS):
    new = {}
    for vi in ball:
        acc = {k: 0.5 * v for k, v in W[vi].items()}
        nb = [v for v in adj.get(vi, ()) if v in W]
        if nb:
            for v in nb:
                for k, w in W[v].items():
                    acc[k] = acc.get(k, 0.0) + 0.5 * w / len(nb)
        s = sum(acc.values())
        new[vi] = {k: v / s for k, v in acc.items()} if s > 1e-9 else acc
    W = new

for vi in ball:
    for g in mesh.vertex_groups:
        g.add([vi], 0.0, 'REPLACE')
for vi, wv in W.items():
    for gi, w in wv.items():
        mesh.vertex_groups[gi].add([vi], w, 'REPLACE')

hi = sorted((max(W[vi].items(), key=lambda kv: kv[1]) for vi in ball), key=lambda kv: -kv[1])
def nm(k): return mesh.vertex_groups[k].name
groups_changed = sorted({nm(k) for vi in ball for k in set(W[vi]) | set(before[vi])
                         if abs(W[vi].get(k, 0) - before[vi].get(k, 0)) > 0.01})
print("WSBAND", json.dumps({
    "file": SRC.split("/")[-1], "mesh": mesh.name, "side": SIDE, "xsign": sign,
    "seed": len(seed), "ring_verts": len(ball), "iters": ITERS,
    "dominant_after": [(nm(k), round(v, 3)) for k, v in hi[:6]],
    "groups_changed": groups_changed,
}, ensure_ascii=False))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
