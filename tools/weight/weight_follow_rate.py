# -*- coding: utf-8 -*-
"""weight_follow_rate.py — 单件「跟脚率」读数（不换骨架，用件自己的 rig）

    blender -b <blend> -P _rigcheck/tools/weight/weight_follow_rate.py -- [--mm 40]

判词口径：推同侧 foot_ik，同侧顶点位移 >0.5mm 的占比。
用途是给 bind_sweep 当对照——生产件若也读不出高跟脚率，说明是尺子坏了，不是件坏了。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))

import json
import os
import sys

import bpy
import numpy as np
from mathutils import Matrix

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
from core.foot_pose import reset_pose_basis, zero_thigh_parent_ik_fk  # noqa: E402
from core.scene_boot import pick_largest_pair  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402

o = parse_kv_argv()
mm = float(o.get("mm", 40))

arm, mesh = pick_largest_pair()


def snap():

    return vert_array(mesh)   # 唯一实现：core/eval.py



def reset():
    zero_thigh_parent_ik_fk(arm)
    reset_pose_basis(arm)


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
