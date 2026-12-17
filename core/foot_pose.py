# -*- coding: utf-8 -*-
"""densify_strain / neighbor_scan 共用：小腿脚部姿态复位与目标腿网格选择。"""
from __future__ import annotations


def zero_thigh_parent_ik_fk(arm):
    """记录并清零 thigh_parent.L/R 的 IK_FK，返回 (par, stored)。"""
    par = [n for n in ("thigh_parent.L", "thigh_parent.R") if arm.pose.bones.get(n)]
    stored = {n: arm.pose.bones[n].get("IK_FK") for n in par}
    for n in par:
        arm.pose.bones[n]["IK_FK"] = 0.0
    return par, stored


def reset_pose(arm):
    """把所有姿态骨 matrix_basis 回单位阵并刷新视图层。"""
    from mathutils import Matrix
    import bpy
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


def pick_leg_mesh(ms, side):
    """选本侧脚/胫权重顶点数最多的网格（权阈值 0.2）；无匹配返回 None。"""
    tag = (f"DEF-foot.{side}", f"DEF-shin.{side}")
    target, best = None, -1
    for m in ms:
        gi = {g.index for g in m.vertex_groups if g.name in tag}
        if not gi:
            continue
        n = sum(1 for v in m.data.vertices if any(g.group in gi and g.weight > 0.2 for g in v.groups))
        if n > best:
            target, best = m, n
    return target
