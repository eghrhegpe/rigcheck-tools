# -*- coding: utf-8 -*-
"""生成非 Rigify 欧拉 Action + NLA 的真实 Blender 夹具（轮换审计用）。

复用 PassRig 生成器得到两套同名 18 骨（DEF-only，非 Rigify 控制骨）的骨架：
  - EulerArm：所有 pose bone rotation_mode=XYZ；带 3 个纯欧拉 Action
    （euler_direct / euler_nla / euler_alt，均打 rotation_euler，部分骨另有 location），
    当前状态是“直接 Action euler_direct + 未静音 NLA Track(euler_nla)”混合求值；
  - MixedArm：不带 Action，供探针预置混合 QUATERNION/XYZ 的姿态后与 EulerArm 交替审计。

用法：
  blender -b --factory-startup --python-exit-code 1 \
      -P fixtures/make_euler_action_fixture.py -- --out /tmp/euler_action.blend
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import make_bind_flow_pass_fixture as base  # noqa: E402

DIRECT_BONES = ("DEF-spine.002", "DEF-spine.003", "DEF-spine.004", "DEF-spine.005",
                "DEF-spine.006", "DEF-upper_arm.L", "DEF-forearm.L", "DEF-thigh.L",
                "DEF-shin.L")
NLA_BONES = ("DEF-foot.L", "DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R",
             "DEF-f_pinky.03.R", "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R")


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--out" in argv:
        return argv[argv.index("--out") + 1]
    return os.path.join(HERE, "euler_action_fixture.blend")


def _slot_for(arm, act):
    slots = list(getattr(act, "slots", []) or [])
    want = "OB" + arm.name
    return next((s for s in slots if getattr(s, "identifier", "") == want), None) \
        or (slots[0] if len(slots) == 1 else None)


def _clear(arm):
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (0.0, 0.0, 0.0)
        pb.location = (0.0, 0.0, 0.0)
        pb.scale = (1.0, 1.0, 1.0)


def _make_euler_action(arm, name, amp, phase, bones, key_location=False):
    ad = arm.animation_data or arm.animation_data_create()
    ad.action = None
    _clear(arm)
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    ad.action = act
    for f, scale in ((1, 0.0), (9, 1.0), (17, 0.0), (25, -1.0)):
        for i, bname in enumerate(bones):
            pb = arm.pose.bones[bname]
            pb.rotation_mode = "XYZ"
            k = amp * (0.65 + 0.35 * ((i + phase) % 5) / 4.0)
            pb.rotation_euler = (k * scale, -0.6 * k * scale, 0.4 * k * scale)
            pb.keyframe_insert("rotation_euler", frame=f)
            if key_location and bname in ("DEF-thigh.L", "DEF-upper_arm.L", "DEF-hand.R"):
                pb.location = (0.01 * scale * (1 + phase * 0.2), -0.015 * scale, 0.02 * scale)
                pb.keyframe_insert("location", frame=f)
    ad.action_slot = _slot_for(arm, act)
    ad.action = None
    _clear(arm)
    return act


def build(out_path):
    base.build(out_path)

    euler = bpy.data.objects["PassRig"]
    euler.name = "EulerArm"
    euler.data.name = "EulerArmData"
    meshes_e = [o for o in bpy.context.scene.objects if o.type == "MESH"]

    mixed = euler.copy()
    mixed.data = euler.data.copy()
    mixed.name = "MixedArm"
    mixed.data.name = "MixedArmData"
    bpy.context.scene.collection.objects.link(mixed)
    if mixed.animation_data is not None:
        mixed.animation_data_clear()
    for me in meshes_e:
        mm = me.copy()
        mm.data = me.data.copy()
        mm.name = me.name + "_M"
        mm.data.name = me.data.name + "_M"
        bpy.context.scene.collection.objects.link(mm)
        mm.parent = mixed
        for mod in mm.modifiers:
            if mod.type == "ARMATURE":
                mod.object = mixed

    old = bpy.data.actions.get("walk_fixture")
    if old is not None:
        bpy.data.actions.remove(old)

    if euler.animation_data is not None:
        euler.animation_data_clear()
    _clear(euler)
    euler_direct = _make_euler_action(euler, "euler_direct", 0.32, 0, DIRECT_BONES,
                                       key_location=True)
    euler_nla = _make_euler_action(euler, "euler_nla", 0.24, 2, NLA_BONES, key_location=True)
    moving = [b.name for b in euler.data.bones if b.name != "root"]
    euler_alt = _make_euler_action(euler, "euler_alt", 0.41, 4, moving, key_location=True)

    ad = euler.animation_data or euler.animation_data_create()
    ad.action = euler_direct
    ad.action_slot = _slot_for(euler, euler_direct)
    ad.use_nla = True
    track = ad.nla_tracks.new()
    track.name = "euler_nla_track"
    strip = track.strips.new("euler_nla_strip", 1, euler_nla)
    strip.frame_start = 1.0
    strip.frame_end = 25.0
    strip.action_frame_start = 1.0
    strip.action_frame_end = 25.0
    nla_slot = _slot_for(euler, euler_nla)
    if hasattr(strip, "action_slot"):
        strip.action_slot = nla_slot
    for attr, val in (("influence", 1.0), ("use_auto_blend", False),
                      ("blend_in", 0.0), ("blend_out", 0.0)):
        if hasattr(strip, attr):
            setattr(strip, attr, val)
    track.mute = False
    strip.mute = False

    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 25
    bpy.context.scene.frame_set(9)
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("WROTE %s armatures=2 meshes=%d bones=%d euler_actions=3 nla_tracks=1"
          % (out_path, len(meshes_e) * 2, len(euler.data.bones)))


if __name__ == "__main__":
    build(_args())