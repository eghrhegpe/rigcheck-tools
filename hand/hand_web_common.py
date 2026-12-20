# -*- coding: utf-8 -*-
"""hand_web_common.py — 蹼区脚本共享的 bpy 上下文加载（延迟 import bpy）。"""


def load_side_context(side, part=""):
    """解析手骨/网格/指骨顶点组；返回 (ctx, None) 或 (None, 中文跳过原因)。"""
    import bpy
    from core import finger_weight_rules as wc

    side = str(side)
    if not part:
        from core import hand_finger_count as fc
        part = fc.pick_part("DEF-hand." + side, "arm_" + side)
    m = bpy.data.objects.get(part)
    arm = next((x for x in bpy.data.objects if x.type == "ARMATURE"
                and ("DEF-hand." + side) in x.data.bones), None)
    if m is None or arm is None:
        return None, "缺件或缺手骨"
    gname = {m.vertex_groups[b.name].index: b.name for b in arm.data.bones
             if b.name in m.vertex_groups and wc.is_finger(b.name, side)}
    if not gname:
        return None, "没有指骨权重"
    return {"side": side, "part": part, "m": m, "arm": arm, "gname": gname}, None