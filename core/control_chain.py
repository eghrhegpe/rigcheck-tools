# -*- coding: utf-8 -*-
"""沿 Copy Transforms 约束 subtarget 上溯控制骨链（deform_controls_sweep / worst_edges 共用）。"""
from __future__ import annotations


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
