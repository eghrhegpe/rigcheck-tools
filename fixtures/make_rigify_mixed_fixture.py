# -*- coding: utf-8 -*-
"""生成真实 Rigify RIG + Metarig 混合资产夹具（同一 .blend 两套骨架）。

在 `make_bind_flow_pass_fixture` 的 7 件 PassRig 基础上：
  - 用 Blender 5.2 内置 Rigify 插件创建默认 human metarig（159 骨）并实际生成
    `RIG-Metarig`（706 骨，含控制骨/DEF 骨/ORG/MCH 与约束图）；
  - 原始 7 件绑定到 RIG 的 DEF 骨；复制 7 件去掉 `DEF-` 前缀绑定到 Metarig；
  - 两套骨架各加一件 `finger_R`（分别绑 `DEF-f_pinky.03.R` / `f_pinky.03.R`），
    让 6 项 audit 姿态全部真实驱动网格，不留 POSE_NOOP；
  - RIG 上保留真实 active Action `rigify_wave`（控制骨四元数关键帧，场景帧 9）；
  - Metarig 无 Action，但设一组非默认欧拉/四元数姿态，验证审计可恢复。

用法：
  blender -b --factory-startup --python-exit-code 1 \
      -P fixtures/make_rigify_mixed_fixture.py -- --out /tmp/rigify_mixed.blend
"""
import math
import os
import sys

import bpy
from mathutils import Quaternion

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import make_bind_flow_pass_fixture as base  # noqa: E402


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--out" in argv:
        return argv[argv.index("--out") + 1]
    return os.path.join(HERE, "rigify_mixed_fixture.blend")


def _add_finger(name, arm, bone_name):
    b = arm.data.bones[bone_name]
    pad = 0.012
    xs = (b.head_local.x, b.tail_local.x)
    ys = (b.head_local.y, b.tail_local.y)
    zs = (b.head_local.z, b.tail_local.z)
    bounds = (min(xs) - pad, max(xs) + pad,
              min(ys) - pad, max(ys) + pad,
              min(zs) - pad, max(zs) + pad)
    return base._mesh_box(name, bounds, 1, bone_name, arm)


def _make_rig_action(rig):
    """给真实 Rigify 控制骨打一条 active Action，保留分层 Action/slot 场景。"""
    rig.animation_data_create()
    ad = rig.animation_data
    act = bpy.data.actions.new("rigify_wave")
    act.use_fake_user = True
    ad.action = act
    ad.action_slot = None
    controls = ("upper_arm_fk.R", "hand_fk.R", "spine_fk.002", "thigh_fk.L")
    for name in controls:
        pb = rig.pose.bones[name]
        pb.rotation_mode = "QUATERNION"
        for frame, angle in ((1, 0.0), (9, 0.22), (17, 0.0), (25, -0.18)):
            pb.rotation_quaternion = (math.cos(angle / 2.0),
                                      math.sin(angle / 2.0), 0.0, 0.0)
            pb.keyframe_insert("rotation_quaternion", frame=frame)
    slots = list(getattr(act, "slots", []) or [])
    want = "OB" + rig.name
    ad.action_slot = next((s for s in slots if getattr(s, "identifier", "") == want), None) \
        or (slots[0] if len(slots) == 1 else None)
    assert ad.action_slot is not None, [getattr(s, "identifier", None) for s in slots]
    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 25
    bpy.context.scene.frame_set(9)
    bpy.context.view_layer.update()


def build(out_path):
    base.build(out_path)
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    assert len(meshes) == 7, len(meshes)

    old_arm = bpy.data.objects["PassRig"]
    for m in meshes:
        m.parent = None
    bpy.data.objects.remove(old_arm, do_unlink=True)
    for act in list(bpy.data.actions):
        bpy.data.actions.remove(act)

    import addon_utils
    addon_utils.enable("rigify", default_set=True, persistent=True)
    bpy.ops.object.armature_human_metarig_add()
    meta = bpy.context.object
    meta.name = "Metarig"
    meta.data.name = "MetarigData"
    bpy.context.view_layer.objects.active = meta
    meta.select_set(True)
    res = bpy.ops.pose.rigify_generate()
    assert res == {"FINISHED"}, res
    rig = bpy.data.objects["RIG-Metarig"]

    for m in meshes:
        m.parent = rig
        for md in m.modifiers:
            if md.type == "ARMATURE":
                md.object = rig

    meta_meshes = []
    for m in meshes:
        mm = m.copy()
        mm.data = m.data.copy()
        mm.name = m.name + "_M"
        mm.data.name = m.data.name + "_M"
        bpy.context.scene.collection.objects.link(mm)
        mm.parent = meta
        for md in mm.modifiers:
            if md.type == "ARMATURE":
                md.object = meta
        for vg in list(mm.vertex_groups):
            if vg.name.startswith("DEF-"):
                vg.name = vg.name[4:]
        meta_meshes.append(mm)

    finger_rig = _add_finger("finger_R", rig, "DEF-f_pinky.03.R")
    finger_meta = _add_finger("finger_R_M", meta, "f_pinky.03.R")

    _make_rig_action(rig)

    # Metarig 非默认姿态：混合欧拉与四元数，证明 Metarig 审计也按骨恢复
    pb = meta.pose.bones["spine.003"]
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (0.12, -0.08, 0.05)
    pb = meta.pose.bones["thigh.L"]
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = Quaternion((0.0, 1.0, 0.0), math.radians(15.0))
    meta.animation_data_clear()

    bpy.context.view_layer.objects.active = rig
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    widgets = [c for c in bpy.data.collections if c.name.startswith("WGTS_")]
    print("WROTE %s armatures=2 asset_meshes=%d bones_rig=%d bones_meta=%d "
          "actions=%d widget_collections=%d ui_texts=%d"
          % (out_path, len(meshes) + len(meta_meshes) + 2,
             len(rig.data.bones), len(meta.data.bones), len(bpy.data.actions),
             len(widgets), len(bpy.data.texts)))


if __name__ == "__main__":
    build(_args())