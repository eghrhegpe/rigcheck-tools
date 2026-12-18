# -*- coding: utf-8 -*-
"""沿 Copy Transforms 约束 subtarget 上溯控制骨链（deform_controls_sweep / worst_edges 共用）。"""
from __future__ import annotations

import re


def fk_candidates(name):
    """DEF 骨 → 控制骨候选名（Rigify 惯例）。

    认三种尾巴：`.L/.R`（upper_arm.L → upper_arm_fk.L）、三位序号（spine.001 → spine_fk.001）、
    无尾巴（spine → spine_fk）；先剥 DEF-/ORG-/MCH- 前缀。
    """
    base = name
    for pre in ("DEF-", "ORG-", "MCH-"):
        if base.startswith(pre):
            base = base[len(pre):]
            break
    m = re.match(r"^(.*?)(\.(?:L|R|\d{3}))?$", base)
    stem, tail = (m.group(1), m.group(2) or "") if m else (base, "")
    out = [stem + "_fk" + tail]
    if tail and tail not in (".L", ".R"):
        out.append(stem + "_fk")
    return out


def control_candidates(arm, bone_name, depth=4):
    """命名映射 + 沿 Copy Transforms 的 subtarget 上溯，返回去重后的候选列表。"""
    cands = [c for c in fk_candidates(bone_name) if c in arm.pose.bones]
    chain = copy_transforms_chain(arm, bone_name, depth)
    out = []
    for c in cands + chain:
        if c not in out:
            out.append(c)
    return out


def copy_transforms_chain(arm, bone_name, depth=4):
    """从 bone_name 出发沿 COPY_TRANSFORMS 的 subtarget 上溯最多 depth 步，去环返回骨名列表。"""
    chain, name, seen = [], bone_name, {bone_name}
    for _ in range(depth):
        pb = arm.pose.bones.get(name)
        if pb is None:
            break
        nxt = None
        for c in pb.constraints:
            if c.type == "COPY_TRANSFORMS" and getattr(c, "subtarget", ""):
                nxt = c.subtarget
                break
        if not nxt or nxt in seen:
            break
        chain.append(nxt)
        seen.add(nxt)
        name = nxt
    return chain
