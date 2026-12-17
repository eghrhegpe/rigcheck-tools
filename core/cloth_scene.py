# -*- coding: utf-8 -*-
"""布料烘焙脚本族共用场景步骤：VRM 初始化、腿部碰撞体、抬腿摆姿。"""
from __future__ import annotations


def init_cloth_scene(src, frames):
    """启用 VRM 插件、打开 src、按 frames 设帧区间、关闭弹簧骨动画并复位姿态。"""
    import addon_utils
    import bpy
    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=src)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, frames
    arm = [o for o in sc.objects if o.type == "ARMATURE"][0]
    arm.data.vrm_addon_extension.spring_bone1.enable_animation = False
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    sc.frame_set(1)
    return sc, arm


def make_leg_colliders(sc, arm, thickness=0.006):
    """把 tripo_part_1/2 的求值网格复制成 COLL_ 碰撞体并隐藏原腿，返回 `[(ob, lg)]`。"""
    import bpy
    legs = []
    for nm in ("tripo_part_1", "tripo_part_2"):
        ob = bpy.data.objects[nm]
        dg = bpy.context.evaluated_depsgraph_get()
        me = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
        lg = bpy.data.objects.new("COLL_" + nm, me)
        lg.matrix_world = ob.matrix_world.copy()
        sc.collection.objects.link(lg)
        for m in list(lg.modifiers):
            lg.modifiers.remove(m)
        lg.modifiers.new("Armature", "ARMATURE").object = arm
        lg.modifiers.new("Collision", "COLLISION")
        lg.collision.thickness_outer = thickness
        lg.collision.cloth_friction = 5.0
        lg.collision.damping = 0.5
        ob.hide_render = ob.hide_viewport = True
        legs.append((ob, lg))
    return legs


def raise_leg_pose(sc, arm, ang, lift=12, settle0=10):
    """抬 L_Thigh 到 ang°（≥60° 时 Calf 跟 0.55 倍），三段关键帧：静止→settle→抬腿。"""
    import math
    th, cf = arm.pose.bones["L_Thigh"], arm.pose.bones["L_Calf"]
    th.rotation_mode = cf.rotation_mode = "XYZ"
    for f, a in ((1, 0.0), (settle0, 0.0), (settle0 + lift, ang)):
        sc.frame_set(f)
        th.rotation_euler[0] = math.radians(a)
        if a >= 60:
            cf.rotation_euler[0] = math.radians(a * 0.55)
        th.keyframe_insert("rotation_euler", index=0, frame=f)
        cf.keyframe_insert("rotation_euler", index=0, frame=f)



def configure_cloth_settings(cs, *, quality=8, mass=0.25, air_damping=1.0,
                             tension=15, shear=5, bending=0.5,
                             vertex_group_mass="PIN", pin_stiffness=1.0, gravity=1.0):
    """布料模拟参数单一契约（cloth_bake 族四脚本共用）。"""
    cs.quality = quality
    cs.mass = mass
    cs.air_damping = air_damping
    cs.tension_stiffness = cs.compression_stiffness = tension
    cs.shear_stiffness = shear
    cs.bending_stiffness = bending
    cs.vertex_group_mass = vertex_group_mass
    cs.pin_stiffness = pin_stiffness
    cs.effector_weights.gravity = gravity
