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


def reset_pose_basis(arm):
    """把所有姿态骨 matrix_basis 回单位阵并刷新视图层（不静音约束；静音版见 core.pose.reset_pose）。"""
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



def apply_split_foot_pose(rig, ik, ik_o, side, D, settle, split=0.6, raise_=0.15):
    """分腿 +0.6D/-0.6D、再抬本侧足 IK 0.15D；两处 settle 后返回。"""
    sgn = 1.0 if side == "L" else -1.0
    rig.pose.bones[ik].location = (0, sgn * split * D / 1000.0, 0)
    if ik_o:
        rig.pose.bones[ik_o].location = (0, -sgn * split * D / 1000.0, 0)
    settle()
    l = list(rig.pose.bones[ik].location)
    l[2] += raise_ * D / 1000.0
    rig.pose.bones[ik].location = l
    settle()


def restore_foot_pose(rig, ik, ik_o, b_me, b_op, settle):
    """还原分腿前记录的 IK location 并 settle。"""
    rig.pose.bones[ik].location = b_me
    if ik_o:
        rig.pose.bones[ik_o].location = b_op
    settle()


# 足部语义契约：IK 候选骨名、链骨族与足区选择阈值（多处脚本曾逐字重复）
FOOT_IK_CANDS = ("足ＩＫ", "foot_ik", "ik_foot")
FOOT_CHAIN_FAMS = ("DEF-shin", "DEF-foot", "DEF-toe", "足", "足首", "つま先", "かかと")
FOOT_BONE_FAMS = FOOT_CHAIN_FAMS + ("foot", "toe", "shin")
FOOT_GROUP_CANDS = ("足", "DEF-foot", "foot")   # 别处 pick_by_side 的候选序不同，保留各自语义
FOOT_REGION_MIN_WEIGHT = 0.2


def side_candidates(cands, side):
    """把无侧别候选名展开成带 .L/.R 后缀的元组。"""
    return tuple(f"{c}.{side}" for c in cands)


def foot_region_vertices(mesh, grp, min_weight=FOOT_REGION_MIN_WEIGHT):
    """按顶点组名称取足区顶点索引（组权重 >= 阈值）。"""
    return [i for i, v in enumerate(mesh.data.vertices)
            if any(mesh.vertex_groups[g.group].name == grp and g.weight >= min_weight for g in v.groups)]


def region_diagonal_mm(rest_v, region):
    """足区 rest 坐标包围盒对角线长度，单位 mm。"""
    import numpy as np
    return float(np.linalg.norm(rest_v[region].max(0) - rest_v[region].min(0))) * 1000.0
