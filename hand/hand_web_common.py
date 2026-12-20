# -*- coding: utf-8 -*-
"""hand_web_common.py — 蹼区脚本共享的 bpy 上下文加载（延迟 import bpy）。"""
import numpy as np


def load_side_context(side, part="", require_groups=True):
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
    if require_groups and not gname:
        return None, "没有指骨权重"
    return {"side": side, "part": part, "m": m, "arm": arm, "gname": gname}, None


def curl_fingers(arm, hp, wc, side, segs):
    """清空姿势后按 .01/.02/.03 三段 curl 指骨（segs 为三元角度列表）。"""
    from mathutils import Matrix
    for b in arm.pose.bones:
        b.rotation_mode = "QUATERNION"
        b.matrix_basis = Matrix.Identity(4)
    for f in [b for b in arm.pose.bones if wc.is_finger(b.name, side)]:
        k = {".01": 0, ".02": 1, ".03": 2}.get("." + f.name.split(".")[1])
        if k is not None and abs(segs[k]) > 1e-6:
            hp.curl_bone(f, segs[k])


def evaluated_world(m):
    """刷新依赖图并返回网格当前世界坐标 Nx3（纯读取，不修改网格）。"""
    import bpy
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = m.evaluated_get(dg).to_mesh()
    P = np.array([m.matrix_world @ v.co for v in me.vertices], float)
    m.evaluated_get(dg).to_mesh_clear()
    return P