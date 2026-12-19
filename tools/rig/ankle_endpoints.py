# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
import os
import sys
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))))
from core.weight import group_name_map  # noqa: E402
from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
from riglib import clear_pose  # noqa: E402
"""ankle_endpoints.py — 打出踝带内最差边两端的精确坐标与权重（判断「脚背错绑」还是「真过渡缺」）"""
import bpy, sys, json
import numpy as np
from core.scene_boot import open_rig_pair  # noqa: E402
from core.foot_pose import zero_thigh_parent_ik_fk  # noqa: E402
from core.mesh_scan import mesh_edges  # noqa: E402
from mathutils import Matrix
argv = _argv()
SRC = argv[0]; SIDE = "L"; MM = 40.0
for i, a in enumerate(argv):
    if a == "--side": SIDE = argv[i + 1]
arm, ob = open_rig_pair(SRC)
zero_thigh_parent_ik_fk(arm)
def snap():

    return vert_array(ob)   # 唯一实现：core/eval.py

clear_pose(arm, keep_mode=True)
rest = snap()
arm.pose.bones[f"foot_ik.{SIDE}"].matrix = Matrix.Translation((0, 0, MM/1000)) @ arm.pose.bones[f"foot_ik.{SIDE}"].matrix
bpy.context.view_layer.update(); cur = snap()
names = group_name_map(ob)
K0 = 0.0
NPZ = argv[1] if len(argv) > 1 and str(argv[1]).endswith('.npz') else None
E = mesh_edges(ob.data)
l0 = np.linalg.norm(rest[E[:,0]] - rest[E[:,1]], axis=1) * 1000
l1 = np.linalg.norm(cur[E[:,0]] - cur[E[:,1]], axis=1) * 1000
d = np.abs(l1 - l0)
knee_z = (arm.matrix_world @ arm.pose.bones[f"DEF-shin.{SIDE}"].head).z
midz = (rest[E[:,0],2] + rest[E[:,1],2]) / 2
m = (d > 3.69) & (l0 >= 4.0) & (midz < knee_z - 0.03)
print("N", int(m.sum()))
if NPZ:
    np.savez(NPZ, mids=(rest[E[:,0]]+rest[E[:,1]])/2, dd=d, mask=m, co=rest)
cand = np.where(m & (d > 3.69))[0]
idx = cand[np.argsort(-d[cand])[:10]]
for i in idx:
    a, b = int(E[i,0]), int(E[i,1])
    wa = [(names[g.group], round(g.weight,2)) for g in ob.data.vertices[a].groups]
    wb = [(names[g.group], round(g.weight,2)) for g in ob.data.vertices[b].groups]
    print(f"d={d[i]:6.2f} l0={l0[i]:5.2f} | A vi={a} z={rest[a,2]*1000:6.1f} {wa} | B vi={b} z={rest[b,2]*1000:6.1f} {wb}")
