# -*- coding: utf-8 -*-
"""权重探针族共用场景启动：打开 blend、取主臂/候选网格、可选复位姿态。"""
from __future__ import annotations
from .scene_boot import pick_largest_armature  # 唯一实现：core/scene_boot.py


def open_weight_scene(src, reset_pose=False):
    """打开 `src`，返回 `(arm, ms)`；`arm` 取骨骼最多的骨架，`ms` 取挂在其上的网格。

    `reset_pose=True` 时清 thigh_parent IK_FK、复位全部 pose bone basis 并更新视图层。
    """
    import bpy
    bpy.ops.wm.open_mainfile(filepath=src)
    arm = pick_largest_armature()
    ms = [o for o in bpy.data.objects if o.type == "MESH"
          and (o.parent == arm or any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers))]
    for o in bpy.data.objects:
        o.hide_set(False)
        o.hide_viewport = False
    if reset_pose:
        from mathutils import Matrix
        for n in ("thigh_parent.L", "thigh_parent.R"):
            if arm.pose.bones.get(n):
                arm.pose.bones[n]["IK_FK"] = 0.0
        for pb in arm.pose.bones:
            pb.matrix_basis = Matrix.Identity(4)
        bpy.context.view_layer.update()
    return arm, ms


def weight_bones(opt, side):
    """`--bones` 逗号列表或默认同侧 foot/shin/toe 三根骨。"""
    return ([b for b in opt("--bones", "").split(",") if b]
            or [f"DEF-foot.{side}", f"DEF-shin.{side}", f"DEF-toe.{side}"])


def load_weight_mesh(src, opt, side):
    """打开场景并装载权重求值网格：返回 `(mesh, me, co_mm, order, W, xs, zs, xsign)`。"""
    import numpy as np
    from core.weight import weight_matrix

    _arm, ms = open_weight_scene(src)
    bones = weight_bones(opt, side)
    mesh = max(ms, key=lambda m: sum(1 for g in m.vertex_groups if g.name in bones))
    me = mesh.data
    mz = mesh.matrix_world
    co = np.array([(mz @ v.co)[:] for v in me.vertices], dtype=np.float64) * 1000.0
    gi = {b: mesh.vertex_groups[b].index for b in bones if mesh.vertex_groups.get(b)}
    order, W = weight_matrix(me, gi)               # core.weight.weight_matrix：唯一实现
    xs, zs = co[:, 0], co[:, 2]
    gi_foot = mesh.vertex_groups[f"DEF-foot.{side}"].index
    fv = [v.index for v in me.vertices if any(gr.group == gi_foot and gr.weight > 0.5 for gr in v.groups)]
    xsign = float(np.sign(sum(np.sign(xs[i]) for i in fv)) or 1.0)
    return mesh, me, co, order, W, xs, zs, xsign
