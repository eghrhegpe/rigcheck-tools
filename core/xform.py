# -*- coding: utf-8 -*-
"""world 空间旋转量：pose 骨相对 rest 的旋转，在 armature 的 world 矩阵下求。

原先在 4 个脚本里各有一份逐字相同的实现（long_edge_cut / procedural_weight_probe /
weight_bind_probe / weight_fix_probe），口径靠人抄。此处为唯一实现。

只依赖传入的 armature 对象，不 import bpy——可在任何持有 arm 的上下文里用。
"""


def world_rot(arm, bone):
    """返回 pose 骨当前旋转（world 空间 3x3），即 pose 矩阵乘 rest 逆。

    arm: bpy.types.Object（ARMATURE）
    bone: 骨名（pose.bones 的 key）
    返回 mathutils.Matrix（3x3）
    """
    pb = arm.pose.bones[bone]
    mr = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    mp = (arm.matrix_world @ pb.matrix).to_3x3()
    return mp @ mr.inverted()
