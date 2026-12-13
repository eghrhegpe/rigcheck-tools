"""ik_worst_edges：找出 IK 抬脚时绝对增量最大的边，并打出两端权重与坐标。

为什么单独一支：`ik_mode_probe` 只给 p99/max 数字，看不出那些毫米落在哪。接缝单点要判
「权重过渡带太窄」还是「拓扑缺口」，必须知道边的中点位置和两端的骨权重组合。

用法：blender -b --factory-startup -P ik_worst_edges.py -- <blend> [--mm 40] [--side L|R] [--top 8]
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import os
from core.eval import vert_map  # noqa: E402  （唯一实现：core/eval.py）

import json
import sys

import bpy
import numpy as np
from mathutils import Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]
MM = 40.0
if "--mm" in argv:
    MM = float(argv[argv.index("--mm") + 1])
TOPN = 8
if "--top" in argv:
    TOPN = int(argv[argv.index("--top") + 1])
SIDES = ["L", "R"]
if "--side" in argv:
    SIDES = [argv[argv.index("--side") + 1]]

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False)
    o.hide_viewport = False
PARENTS = [n for n in ("thigh_parent.L", "thigh_parent.R") if arm.pose.bones.get(n)]
for n in PARENTS:
    arm.pose.bones[n]["IK_FK"] = 0.0


def snap():

    return vert_map(ms)   # 唯一实现：core/eval.py



for side in SIDES:
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    rest = snap()
    best = None
    for m in ms:
        gi = {g.name: g.index for g in m.vertex_groups}
        if f"DEF-foot.{side}" not in gi:
            continue
        n = sum(1 for v in m.data.vertices for g in v.groups
                if g.group == gi[f"DEF-foot.{side}"] and g.weight > 0.5)
        if best is None or n > best[1]:
            best = (m, n)
    if best is None:
        print("WORST", side, "NO_MESH")
        continue
    mesh = best[0]
    vg = {g.name: g.index for g in mesh.vertex_groups}
    names = {g.index: g.name for g in mesh.vertex_groups}
    restv = rest[mesh.name]
    knee_z = (arm.matrix_world @ arm.pose.bones[f"DEF-shin.{side}"].head).z
    band = np.zeros(len(restv), dtype=bool)
    idx = {vg[n] for n in (f"DEF-shin.{side}", f"DEF-foot.{side}") if n in vg}
    band[:] = [sum(g.weight for g in v.groups if g.group in idx) > 0.5 for v in mesh.data.vertices]
    band &= restv[:, 2] < knee_z - 0.03
    edges = np.array([e.vertices[:] for e in mesh.data.edges], dtype=np.int64)
    keep = band[edges[:, 0]] & band[edges[:, 1]]
    be = edges[keep]
    bl0 = np.linalg.norm(restv[be[:, 0]] - restv[be[:, 1]], axis=1)
    arm.pose.bones[f"foot_ik.{side}"].matrix = (
        Matrix.Translation((0, 0, MM / 1000.0)) @ arm.pose.bones[f"foot_ik.{side}"].matrix)
    bpy.context.view_layer.update()
    cur = snap()
    l1 = np.linalg.norm(cur[mesh.name][be[:, 0]] - cur[mesh.name][be[:, 1]], axis=1)

    def topw(vi):
        w = sorted(((names[g.group], round(g.weight, 2)) for g in mesh.data.vertices[vi].groups),
                   key=lambda t: -t[1])[:3]
        return w

    order = np.argsort(-(l1 - bl0))[:TOPN]
    print("WORST", side, "mesh", mesh.name, "edges", int(keep.sum()))
    for k in order:
        a, b = be[k]
        mid = (restv[a] + restv[b]) / 2 * 1000
        print("E", round(float((l1[k] - bl0[k]) * 1000), 2), "mm  l0",
              round(float(bl0[k]) * 1000, 2), "  mid(x,y,z)mm",
              [round(float(x), 1) for x in mid], " A", topw(a), " B", topw(b))
