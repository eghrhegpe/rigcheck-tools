"""wsmooth_band：在指定「z 带 + 侧别」的顶点上做局部权重平滑（邻接环扩展 R 层）。

用于验证「最差接缝边的单点权重台阶」是否可以靠局部平滑削掉。
种子：x 符号匹配且 z ∈ [zmin, zmax]，再向外 BFS R 层。平滑核：自身 50% + 邻点均值 50%，k 次，最后一次归一。
用法：blender -b --factory-startup -P wsmooth_band.py -- <blend> <out.blend> --zmin 90 --zmax 130 --side R [--rings 2] [--iters 2]
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from core.ring_expand import ring_ball  # noqa: E402
from core import cli
from core.weight import best_weighted_mesh, group_index_map
from core.weight_smooth import neighbor_blend_weights, write_vertex_weight_map  # noqa: E402
from core.mesh_scan import mesh_adjacency  # noqa: E402
import json
import sys

import bpy
import numpy as np
from mathutils import Matrix

argv = _argv()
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
mesh, best_n = best_weighted_mesh(meshes, (f"DEF-foot.{SIDE}", f"DEF-shin.{SIDE}"))
vg = group_index_map(mesh)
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
adj = mesh_adjacency(mesh.data, as_set=True)
ball = ring_ball(seed, adj, RINGS)
W = {vi: {g.group: g.weight for g in mesh.data.vertices[vi].groups if g.weight > 0} for vi in ball}
before = {vi: dict(W[vi]) for vi in ball}
W = neighbor_blend_weights(W, adj, iterations=ITERS)
write_vertex_weight_map(mesh, W)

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
