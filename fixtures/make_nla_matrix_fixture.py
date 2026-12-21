# -*- coding: utf-8 -*-
"""生成多 Track NLA + Strip 参数组合的真实 Blender 夹具。

复用 PassRig 生成器得到非 Rigify 的 18 骨纯 XYZ 骨架 NlaArm，配 4 个纯欧拉 Action：
  - nla_active：直接 Action，作用在脊柱（DEF-spine.002..005）；
  - nla_base：NLA Track `base_track`，REPLACE，作用在左臂/左腿；
  - nla_add：NLA Track `add_track`，ADD，与 base 在左臂重叠，并额外驱动 DEF-spine.006；
  - nla_time：NLA Track `time_track`，REPLACE，action_frame 1..9，
    repeat=2.0、scale=2.0（场景 1..33 帧映射两次拉伸后的周期），作用在右侧肢体。
默认帧 9 同时求值直接 Action + 3 条未静音 NLA Track。

用法：
  blender -b --factory-startup --python-exit-code 1 \
      -P fixtures/make_nla_matrix_fixture.py -- --out /tmp/nla_matrix.blend
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import make_bind_flow_pass_fixture as base  # noqa: E402
import make_euler_action_fixture as efixture  # noqa: E402

ACTIVE_BONES = ("DEF-spine.002", "DEF-spine.003", "DEF-spine.004", "DEF-spine.005")
BASE_BONES = ("DEF-upper_arm.L", "DEF-forearm.L", "DEF-thigh.L", "DEF-shin.L", "DEF-foot.L")
ADD_BONES = ("DEF-upper_arm.L", "DEF-forearm.L", "DEF-spine.006")
TIME_BONES = ("DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R", "DEF-f_pinky.03.R",
              "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R")


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--out" in argv:
        return argv[argv.index("--out") + 1]
    return os.path.join(HERE, "nla_matrix_fixture.blend")


def _new_strip(track, strip_name, action, arm, frame_start=1.0, frame_end=25.0,
               action_frame_start=1.0, action_frame_end=25.0):
    strip = track.strips.new(strip_name, int(frame_start), action)
    slot = efixture._slot_for(arm, action)
    if slot is not None and hasattr(strip, "action_slot"):
        strip.action_slot = slot
    strip.frame_start = float(frame_start)
    strip.action_frame_start = float(action_frame_start)
    strip.action_frame_end = float(action_frame_end)
    strip.frame_end = float(frame_end)
    strip.blend_type = "REPLACE"
    strip.extrapolation = "HOLD"
    strip.use_reverse = False
    strip.use_sync_length = True
    strip.mute = False
    for attr, val in (("influence", 1.0), ("use_auto_blend", False),
                      ("blend_in", 0.0), ("blend_out", 0.0),
                      ("use_animated_influence", False), ("use_animated_time", False),
                      ("strip_time", 0.0)):
        if hasattr(strip, attr):
            setattr(strip, attr, val)
    return strip


def _configure_time(strip, repeat=2.0, scale=2.0):
    # 先回到 1x/1x，再设置 repeat/scale；use_sync_length 会联动 frame_end。
    strip.repeat = 1.0
    strip.scale = 1.0
    strip.repeat = float(repeat)
    strip.scale = float(scale)


def build(out_path):
    base.build(out_path)
    arm = bpy.data.objects["PassRig"]
    arm.name = "NlaArm"
    arm.data.name = "NlaArmData"
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    for bones in (ACTIVE_BONES, BASE_BONES, ADD_BONES, TIME_BONES):
        missing = [b for b in bones if b not in arm.pose.bones]
        assert not missing, "fixture bone missing: %s" % missing

    old = bpy.data.actions.get("walk_fixture")
    if old is not None:
        bpy.data.actions.remove(old)
    if arm.animation_data is not None:
        arm.animation_data_clear()
    efixture._clear(arm)

    a_active = efixture._make_euler_action(arm, "nla_active", 0.18, 0, ACTIVE_BONES,
                                           key_location=False)
    a_base = efixture._make_euler_action(arm, "nla_base", 0.30, 1, BASE_BONES,
                                         key_location=True)
    a_add = efixture._make_euler_action(arm, "nla_add", 0.15, 3, ADD_BONES,
                                        key_location=True)
    a_time = efixture._make_euler_action(arm, "nla_time", 0.25, 2, TIME_BONES,
                                          key_location=True)

    ad = arm.animation_data or arm.animation_data_create()
    ad.action = a_active
    ad.action_slot = efixture._slot_for(arm, a_active)
    ad.use_nla = True

    t_base = ad.nla_tracks.new()
    t_base.name = "base_track"
    _new_strip(t_base, "base_strip", a_base, arm)
    t_base.mute = False

    t_add = ad.nla_tracks.new()
    t_add.name = "add_track"
    s_add = _new_strip(t_add, "add_strip", a_add, arm)
    s_add.blend_type = "ADD"
    t_add.mute = False

    t_time = ad.nla_tracks.new()
    t_time.name = "time_track"
    s_time = _new_strip(t_time, "time_strip", a_time, arm,
                        action_frame_start=1.0, action_frame_end=9.0)
    _configure_time(s_time, repeat=2.0, scale=2.0)
    t_time.mute = False
    assert abs(s_time.frame_end - 33.0) < 1e-4, s_time.frame_end
    assert abs(s_time.repeat - 2.0) < 1e-4 and abs(s_time.scale - 2.0) < 1e-4

    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 33
    bpy.context.scene.frame_set(9)
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("WROTE %s armatures=1 meshes=%d bones=%d actions=4 nla_tracks=3"
          % (out_path, len(meshes), len(arm.data.bones)))


if __name__ == "__main__":
    build(_args())