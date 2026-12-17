# -*- coding: utf-8 -*-
"""VRM 弹簧骨碰撞体脚本共用：启用插件、取 spring_bone1、重载后按 uuid 回填组引用。"""
from __future__ import annotations


def enable_vrm_addon():
    import addon_utils
    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)


def spring_bone1():
    import bpy
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    return arm.data.vrm_addon_extension.spring_bone1


def relink_collider_uuids(path):
    """重新打开 blend，按 collider.uuid 回填 collider_groups[0] 中断裂/过期的引用并保存。"""
    import bpy
    bpy.ops.wm.open_mainfile(filepath=path)
    enable_vrm_addon()
    sb = spring_bone1()
    cols = {c.name: c for c in sb.colliders}
    g = sb.collider_groups[0]
    fixed = 0
    for it in g.colliders:
        c = cols.get(it.name)
        if c is not None and it.collider_uuid != c.uuid:
            it.collider_uuid = c.uuid
            fixed += 1
    bpy.ops.wm.save_as_mainfile(filepath=path)
    print("PASS2 fixed=%d refs=%s" % (fixed, [i.name for i in g.colliders]))
