# -*- coding: utf-8 -*-
"""core/arm/mirror_rules.py — 右臂 DEF 骨镜像修复的筛选与坐标规则（纯 stdlib）。

从 `tools/rig/arm_mirror_fix.py` 拆出：哪些骨归手臂链、.R 侧筛选、
关于 YZ 平面（x 取反）的坐标/roll 镜像。bpy EditBone 读写留在脚本。
"""
from __future__ import annotations

ARM_BASES = frozenset({
    "shoulder", "upper_arm", "forearm", "hand", "palm", "thumb",
    "f_index", "f_middle", "f_ring", "f_pinky",
})


def arm_mirror_base(bone_name):
    """`DEF-<base>.R` 且 base ∈ 手臂链 → 返回 base；否则 None。"""
    if not isinstance(bone_name, str):
        return None
    if not bone_name.startswith("DEF-") or not bone_name.endswith(".R"):
        return None
    base = bone_name[4:-2]
    return base if base in ARM_BASES else None


def mirror_point(p):
    """绕 YZ 平面镜像：x 取反，y/z 不变；接受 tuple/list/mathutils.Vector。"""
    return (-p[0], p[1], p[2])


def mirror_roll(roll):
    """roll 镜像取负。"""
    return -roll