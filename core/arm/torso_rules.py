# -*- coding: utf-8 -*-
"""core/arm/torso_rules.py — 臂×躯干交界判读规则（纯 stdlib）。

从 `tools/rig/rig_arm_torso_probe.py` 拆出：骨名归类、骨对归并、左右侧判定、
band 高度换算与「环 / 条」形状判据。bpy 网格采集与 JSON 输出留在探针脚本。
"""
from __future__ import annotations

ARM_TOKENS = ("shoulder", "upper_arm", "forearm", "hand", "palm", "f_index", "thumb")
TORSO_TOKENS = ("spine", "pelvis", "breast", "torso", "hips", "chest")


def classify_bone(name):
    """骨名 → "arm" / "torso" / None；arm 优先（同含两类 token 时归 arm）。"""
    if any(k in name for k in ARM_TOKENS):
        return "arm"
    if any(k in name for k in TORSO_TOKENS):
        return "torso"
    return None


def pair_key(a, b):
    """无序骨对键：'A|B'（按字典序）。"""
    return "|".join(sorted((a, b)))


def side_of_pair(a, b):
    """骨对侧别：任意一端 .L → L，任意一端 .R → R（L 优先），否则 '?'。"""
    if a.endswith(".L") or b.endswith(".L"):
        return "L"
    if a.endswith(".R") or b.endswith(".R"):
        return "R"
    return "?"


def edge_shape(span_x, span_y, span_z, ratio=3.0):
    """xz 投影形状：max(x,y)/z 跨度比 > ratio 判 ring（一圈），否则 strip（一条）。"""
    return "ring" if (max(span_x, span_y) / max(span_z, 1e-6)) > ratio else "strip"


def z_band(zmin, H, zlo, zhi):
    """归一高度带 [zlo, zhi]（按 H 缩放）→ 模型绝对 z 区间。"""
    return zmin + zlo * H, zmin + zhi * H