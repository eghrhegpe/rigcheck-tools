"""wsmooth_worst：只在最差接缝边的顶点环内做局部权重平滑（不改几何、不全局重投）。

流程：IK 置 IK 态 → 抬 40mm 找该侧 abs 位移最大的 K 条边 → 复位 → 从这些边两端 BFS R 环
→ 在这些环顶点上跑 k 次「自身 50% + 邻点均值 50%」的权重平滑 → 归一 → 存盘。
同侧、同肢体优先：平滑时只动被命中顶点，邻点仅在网格拓扑上取，不做跨侧跳。
用法：blender -b --factory-startup -P wsmooth_worst.py -- <blend> <out.blend> [--side R] [--rings 2] [--iters 2] [--edges 6] [--mm 40]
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
SIDE = opt("--side", "R")
RINGS = opt("--rings", 2)
ITERS = opt("--iters", 2)
KEDGE = opt("--edges", 6)
MM = opt("--mm", 40.0)

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False
for n in ("thigh_parent.L", "thigh_parent.R"):
    pb = arm.pose.bones.get(n)
    if pb and "IK_FK" in pb.keys():
        pb["IK_FK"] = 0.0
bpy.context.view_layer.update()

vgname = {}
mesh = None
best_n = 0
for m in [o for o in bpy.data.objects if o.type == 'MESH']:
    gi = m.vertex_groups.get(f"DEF-foot.{SIDE}")
    if gi is None:
        continue
    n = sum(1 for v in m.data.vertices if any(g.group == gi.index and g.weight > 0.5 for g in v.groups))
    if n > best_n:
        best_n, mesh = n, m
if mesh is None:
    print("WSMOOTH", json.dumps({"error": "NO_MESH"}))
    sys.exit(0)

def settle():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def snap(mat):
    settle()
    dg = bpy.context.evaluated_depsgraph_get()
    e = mat.evaluated_get(dg)
    me = e.to_mesh()
    P = np.array([(e.matrix_world @ v.co)[:] for v in me.vertices])
    e.to_mesh_clear()
    return P

for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
snap(mesh)  # 丢弃首帧，避免存盘姿态残留
P0 = snap(mesh)
ik = arm.pose.bones[f"foot_ik.{SIDE}"]
ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ ik.matrix
P1 = snap(mesh)
# 用位移方向判左右侧符号，避免写死
sgn = 1 if np.abs(P1 - P0)[np.abs(P1 - P0).sum(1) > 0].shape[0] else 0
edges = np.array([[e.vertices[0], e.vertices[1]] for e in mesh.data.edges])
mid = (P0[edges[:, 0]] + P0[edges[:, 1]]) / 2
dd = np.linalg.norm(P1 - P0, axis=1)
side_pos = dd[P0[:, 0] > 0].mean() if (P0[:, 0] > 0).any() else 0
side_neg = dd[P0[:, 0] < 0].mean() if (P0[:, 0] < 0).any() else 0
sign = 1 if side_pos > side_neg else -1
keep = (mid[:, 0] * sign) > 0
d = np.linalg.norm(P1[edges[:, 0]] - P0[edges[:, 0]], axis=1) + np.linalg.norm(P1[edges[:, 1]] - P0[edges[:, 1]], axis=1)
order = np.where(keep)[0]
order = order[np.argsort(-d[order])][:KEDGE]
seed = set()
for i in order:
    seed.update(int(x) for x in edges[i])
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)

adj = {}
for a, b in edges:
    adj.setdefault(int(a), set()).add(int(b))
    adj.setdefault(int(b), set()).add(int(a))
ball = set(seed)
front = set(seed)
for _ in range(RINGS):
    nxt = set()
    for v in front:
        nxt |= adj.get(v, set())
    ball |= nxt
    front = nxt

def wvec(vi):
    return {g.group: g.weight for g in mesh.data.vertices[vi].groups if g.weight > 0}

W = {vi: wvec(vi) for vi in ball}
before = {vi: dict(W[vi]) for vi in ball}
touched_groups = set()
for it in range(ITERS):
    newW = {}
    for vi in ball:
        nb = [v for v in adj.get(vi, ()) if v in W]
        acc = dict(W[vi])
        for k in acc:
            acc[k] *= 0.5
        if nb:
            for v in nb:
                for k, w in W[v].items():
                    acc[k] = acc.get(k, 0.0) + 0.5 * w / len(nb)
        s = sum(acc.values())
        if s > 1e-9:
            acc = {k: v / s for k, v in acc.items()}
        newW[vi] = acc
    W = newW
touched_groups = {k for vi in ball for k in W[vi]}

for vi in ball:
    for g in mesh.vertex_groups:
        g.add([vi], 0.0, 'REPLACE')
for vi, wv in W.items():
    for gi, w in wv.items():
        mesh.vertex_groups[gi].add([vi], w, 'REPLACE')

def topw(vi, n=3):
    return [(mesh.vertex_groups[g].name, round(w, 3)) for g, w in sorted(W[vi].items(), key=lambda x: -x[1])[:n]]
rec = {"file": SRC.split("/")[-1], "side": SIDE, "seed_edges": int(len(seed)), "ring_verts": len(ball),
       "iters": ITERS, "touched_groups": len(touched_groups),
       "worst_edges_before": [round(float(d[i]), 2) for i in order[:4]],
       "weight_changed_max": round(max((abs(W[vi].get(k, 0) - before[vi].get(k, 0))
                                        for vi in ball for k in set(W[vi]) | set(before[vi])), default=0), 3),
       "sample_after": topw(sorted(seed)[0])}
print("WSMOOTH", json.dumps(rec, ensure_ascii=False))
bpy.ops.wm.save_as_mainfile(filepath=OUT)
