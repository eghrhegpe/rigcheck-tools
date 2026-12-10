# -*- coding: utf-8 -*-
"""follow_rate.py — 单件「跟脚率」读数（不换骨架，用件自己的 rig）

    blender -b <blend> -P _rigcheck/follow_rate.py -- [--mm 40]

判词口径：推同侧 foot_ik，同侧顶点位移 >0.5mm 的占比。
用途是给 bind_sweep 当对照——生产件若也读不出高跟脚率，说明是尺子坏了，不是件坏了。
"""
import json
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv  # noqa: E402

o = parse_kv_argv()
mm = float(o.get("mm", 40))

arm = max([x for x in bpy.data.objects if x.type == "ARMATURE"], key=lambda x: len(x.data.bones))
mesh = max([x for x in bpy.data.objects if x.type == "MESH"
            and any(m.type == "ARMATURE" for m in x.modifiers)], key=lambda x: len(x.data.vertices))


def snap():
    bpy.context.view_layer.update()
    ev = mesh.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    arr = np.array([(ev.matrix_world @ v.co)[:] for v in me.vertices])
    ev.to_mesh_clear()
    return arr


def reset():
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    for n in ("thigh_parent.L", "thigh_parent.R"):
        if arm.pose.bones.get(n):
            arm.pose.bones[n]["IK_FK"] = 0.0
    bpy.context.view_layer.update()


reset()
# 左右分界必须用骨架自己的左右轴（两髋头连线），不能用世界 X：
# 件可能整体转 90°，那时左右在 Y 上；按 X 分会把 85% 顶点算成「左侧」。
_base = snap()
_bL = arm.matrix_world @ arm.data.bones["DEF-thigh.L"].head_local
_bR = arm.matrix_world @ arm.data.bones["DEF-thigh.R"].head_local
_axis = (_bL - _bR).normalized()
_mid = (_bL + _bR) / 2
xs = (_base - np.array(_mid)) @ np.array(_axis)
res = dict(file=os.path.basename(bpy.data.filepath), rig=arm.name, verts=len(mesh.data.vertices), mm=mm)
for side, sgn in (("L", 1.0), ("R", -1.0)):
    pb = arm.pose.bones.get("foot_ik.%s" % side)
    if pb is None:
        res[side] = dict(err="NO_IK")
        continue
    reset()
    b = snap()
    pb.matrix = Matrix.Translation((0, 0, mm / 1000.0)) @ pb.matrix
    bpy.context.view_layer.update()
    d = np.linalg.norm(snap() - b, axis=1) * 1000.0
    m = (xs * sgn) > 0.02
    res[side] = dict(n=int(m.sum()),
                     follow=round(float((d[m] > 0.5).mean()), 3) if m.any() else None,
                     max_mm=round(float(d[m].max()), 2) if m.any() else None)
reset()
print("FOLLOW " + json.dumps(res, ensure_ascii=False))
