"""core/bone_edit.py — Blender 编辑模式下移动骨骼 head 的共用实现。"""
from __future__ import annotations


def edit_bone_heads(arm, names, transform):
    """进入编辑模式，用 transform(head) 改写指定骨的 head，再回对象模式并刷新。"""
    import bpy
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for nm in names:
        eb = arm.data.edit_bones[nm]
        h = eb.head.copy()
        eb.head = transform(h)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.context.view_layer.update()
