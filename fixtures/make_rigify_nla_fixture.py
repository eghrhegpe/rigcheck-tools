# -*- coding: utf-8 -*-
"""生成真实 Rigify RIG + Metarig 混合资产的 NLA 组合验收夹具。

复用 `make_rigify_mixed_fixture` 的真实 Rigify（706 骨 RIG + 159 骨 Metarig）：
  - 原 active Action `rigify_wave` 移入底层 `rig_wave_track/rig_wave_strip`
    （场景 101..149，action 1..25，scale=2，REPLACE）；
  - 上层两条 NLA 组合轨道（场景 101..149）：
    * `rig_nla_swing_track/rig_nla_swing_strip`：动作 `rig_nla_swing`（控制骨四元数），
      REPLACE + Animated Strip Time(cyclic) + Animated Influence；
      strip_time 键 101/113/125/137/149 -> 3/11/25/37/49；
      influence 局部曲线 LINEAR 键 -> 0.80/0.30/0.90/0.40/0.15；
    * `rig_nla_add_track/rig_nla_add_strip`：动作 `rig_nla_add`（与 swing 共享
      upper_arm_fk.L / hand_fk.R，另有独立控制骨），ADD + Animated Strip Time +
      Animated Influence；
      strip_time 键 101/113/125/137/149 -> 1/5.5/17.5/21/25；
      influence 键 -> 0.25/0.85/0.40/0.75/0.55；
  - 两条默认静音的 Auto Blend 轨道（场景重叠窗 108..113）：
    * `rig_auto_low_track/rig_auto_low_strip`：动作 `rig_auto_low`，REPLACE，
      101..113 / action 1..25 / scale=0.5，strip_time 键 101/108/113/120 -> 18/25/30/30，
      cyclic Animated Strip Time 预置、Animated Influence 预置曲线（开关默认关闭）；
    * `rig_auto_high_track/rig_auto_high_strip`：动作 `rig_auto_high`，ADD，
      108..120 / action 1..25 / scale=0.5，strip_time 键 108/113/120 -> 4/9/9，
      非 cyclic Animated Strip Time 预置、Animated Influence 预置曲线（开关默认关闭）；
  - active Action `rig_nla_driver` 仅含四条 Strip 的 strip_time F-Curve（无骨骼曲线，
    避免隔离采样时被 active Action 的骨骼姿态污染）。

用法：
  blender -b --factory-startup --python-exit-code 1 \
      -P fixtures/make_rigify_nla_fixture.py -- --out /tmp/rigify_nla.blend
"""
import os
import sys

import bpy
from mathutils import Quaternion

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import make_rigify_mixed_fixture as mixed  # noqa: E402

SWING_BONES = ("upper_arm_fk.L", "forearm_fk.L", "hand_fk.R",
               "spine_fk.002", "thigh_fk.L")
ADD_BONES = ("upper_arm_fk.L", "hand_fk.R", "upper_arm_fk.R",
             "thigh_fk.R", "shin_fk.R")
SWING_TIME = ((101.0, 3.0), (113.0, 11.0), (125.0, 25.0),
              (137.0, 37.0), (149.0, 49.0))
ADD_TIME = ((101.0, 1.0), (113.0, 5.5), (125.0, 17.5),
            (137.0, 21.0), (149.0, 25.0))
SWING_INFL = ((101.0, 0.80), (113.0, 0.30), (125.0, 0.90),
              (137.0, 0.40), (149.0, 0.15))
ADD_INFL = ((101.0, 0.25), (113.0, 0.85), (125.0, 0.40),
            (137.0, 0.75), (149.0, 0.55))
AUTO_LOW_BONES = ("upper_arm_fk.L", "forearm_fk.L", "hand_fk.L",
                  "spine_fk.002", "thigh_fk.L")
AUTO_HIGH_BONES = ("upper_arm_fk.L", "hand_fk.R", "upper_arm_fk.R",
                   "thigh_fk.R", "shin_fk.R")
AUTO_TIME_LOW = ((101.0, 18.0), (108.0, 25.0), (113.0, 30.0), (120.0, 30.0))
AUTO_TIME_HIGH = ((108.0, 4.0), (113.0, 9.0), (120.0, 9.0))
AUTO_INFL_LOW = ((101.0, 0.2), (108.0, 0.2), (113.0, 0.8), (120.0, 0.8))
AUTO_INFL_HIGH = ((101.0, 0.9), (108.0, 0.9), (113.0, 0.1), (120.0, 0.1))


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--out" in argv:
        return argv[argv.index("--out") + 1]
    return os.path.join(HERE, "rigify_nla_fixture.blend")


def _slot_for(rig, act):
    slots = list(getattr(act, "slots", []) or [])
    want = "OB" + rig.name
    return next((s for s in slots if getattr(s, "identifier", "") == want), None) \
        or (slots[0] if len(slots) == 1 else None)


def _set_linear(act):
    for layer in getattr(act, "layers", []) or []:
        for st in getattr(layer, "strips", []) or []:
            for cb in getattr(st, "channelbags", []) or []:
                for fc in cb.fcurves:
                    for k in fc.keyframe_points:
                        k.interpolation = "LINEAR"


def _write_influence_curve(strip, keys):
    strip.use_animated_influence = True
    fc = strip.fcurves.find("influence")
    if fc is None:
        raise RuntimeError("Blender 未自动创建 strip.fcurves['influence']")
    fc.keyframe_points.clear()
    for frame, value in keys:
        kp = fc.keyframe_points.insert(float(frame), float(value))
        kp.interpolation = "LINEAR"
    fc.update()
    return fc


def _new_strip(track, name, action, rig, frame_start, frame_end,
               action_start, action_end, blend="REPLACE", scale=1.0):
    strip = track.strips.new(name, int(round(frame_start)), action)
    slot = _slot_for(rig, action)
    if slot is not None and hasattr(strip, "action_slot"):
        strip.action_slot = slot
    strip.use_sync_length = False
    strip.action_frame_start = float(action_start)
    strip.action_frame_end = float(action_end)
    strip.scale = float(scale)
    strip.repeat = 1.0
    strip.frame_start = float(frame_start)
    strip.frame_end = float(frame_end)
    strip.blend_type = blend
    strip.extrapolation = "HOLD"
    strip.use_reverse = False
    strip.influence = 1.0
    strip.use_auto_blend = False
    strip.blend_in = 0.0
    strip.blend_out = 0.0
    strip.use_animated_influence = False
    strip.use_animated_time = False
    strip.use_animated_time_cyclic = False
    strip.mute = False
    return strip


def _make_rig_quat_action(rig, name, amp, phase, bones):
    ad = rig.animation_data
    old_action, old_slot = ad.action, ad.action_slot
    ad.action = None
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    ad.action = act
    ad.action_slot = None
    axes = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))
    for i, bname in enumerate(bones):
        pb = rig.pose.bones[bname]
        pb.rotation_mode = "QUATERNION"
        axis = axes[(i + phase) % 3]
        for frame, k in ((1, 0.0), (9, 1.0), (17, 0.0), (25, -1.0)):
            angle = amp * k * (0.8 + 0.2 * ((i + phase) % 3) / 2.0)
            pb.rotation_quaternion = Quaternion(axis, angle)
            pb.keyframe_insert("rotation_quaternion", frame=frame)
    slots = list(getattr(act, "slots", []) or [])
    want = "OB" + rig.name
    slot = next((s for s in slots if getattr(s, "identifier", "") == want), None) \
        or (slots[0] if len(slots) == 1 else None)
    assert slot is not None, [getattr(s, "identifier", None) for s in slots]
    ad.action = old_action
    if old_action is not None:
        ad.action_slot = old_slot
    return act, slot


def build(out_path):
    mixed.build(out_path)
    rig = bpy.data.objects["RIG-Metarig"]
    meta = bpy.data.objects["Metarig"]
    bpy.context.view_layer.objects.active = rig
    ad = rig.animation_data or rig.animation_data_create()
    for bones in (SWING_BONES, ADD_BONES, AUTO_LOW_BONES, AUTO_HIGH_BONES):
        missing = [b for b in bones if b not in rig.pose.bones]
        assert not missing, "Rigify control bone missing: %s" % missing

    wave = ad.action
    wave_slot = ad.action_slot
    assert wave is not None and wave.name == "rigify_wave", getattr(wave, "name", None)
    ad.action = None
    ad.use_nla = True
    t_wave = ad.nla_tracks.new()
    t_wave.name = "rig_wave_track"
    s_wave = _new_strip(t_wave, "rig_wave_strip", wave, rig,
                        101, 149, 1, 25, blend="REPLACE", scale=2.0)
    if wave_slot is not None and hasattr(s_wave, "action_slot"):
        s_wave.action_slot = wave_slot
    t_wave.mute = False

    a_swing, _ = _make_rig_quat_action(rig, "rig_nla_swing", 0.26, 1, SWING_BONES)
    a_add, _ = _make_rig_quat_action(rig, "rig_nla_add", 0.18, 2, ADD_BONES)
    a_auto_low, _ = _make_rig_quat_action(rig, "rig_auto_low", 0.22, 0, AUTO_LOW_BONES)
    a_auto_high, _ = _make_rig_quat_action(rig, "rig_auto_high", 0.16, 2, AUTO_HIGH_BONES)

    t_sw = ad.nla_tracks.new()
    t_sw.name = "rig_nla_swing_track"
    s_sw = _new_strip(t_sw, "rig_nla_swing_strip", a_swing, rig,
                      101, 149, 1, 25, blend="REPLACE")
    s_sw.use_animated_time = True
    s_sw.use_animated_time_cyclic = True
    _write_influence_curve(s_sw, SWING_INFL)
    t_sw.mute = False

    t_add = ad.nla_tracks.new()
    t_add.name = "rig_nla_add_track"
    s_add = _new_strip(t_add, "rig_nla_add_strip", a_add, rig,
                       101, 149, 1, 25, blend="ADD")
    s_add.use_animated_time = True
    _write_influence_curve(s_add, ADD_INFL)
    t_add.mute = False

    t_lo = ad.nla_tracks.new()
    t_lo.name = "rig_auto_low_track"
    s_lo = _new_strip(t_lo, "rig_auto_low_strip", a_auto_low, rig,
                      101, 113, 1, 25, blend="REPLACE", scale=0.5)
    s_lo.use_animated_time = True
    s_lo.use_animated_time_cyclic = True
    _write_influence_curve(s_lo, AUTO_INFL_LOW)
    s_lo.use_animated_influence = False
    t_lo.mute = True

    t_hi = ad.nla_tracks.new()
    t_hi.name = "rig_auto_high_track"
    s_hi = _new_strip(t_hi, "rig_auto_high_strip", a_auto_high, rig,
                      108, 120, 1, 25, blend="ADD", scale=0.5)
    s_hi.use_animated_time = True
    s_hi.use_animated_time_cyclic = False
    _write_influence_curve(s_hi, AUTO_INFL_HIGH)
    s_hi.use_animated_influence = False
    t_hi.mute = True

    drv = bpy.data.actions.new("rig_nla_driver")
    drv.use_fake_user = True
    dslot = drv.slots.new(id_type="OBJECT", name=rig.name)
    ad.action = drv
    ad.action_slot = dslot
    ad.use_nla = True
    for trk, stp, keys in (("rig_nla_swing_track", "rig_nla_swing_strip", SWING_TIME),
                           ("rig_nla_add_track", "rig_nla_add_strip", ADD_TIME),
                           ("rig_auto_low_track", "rig_auto_low_strip", AUTO_TIME_LOW),
                           ("rig_auto_high_track", "rig_auto_high_strip", AUTO_TIME_HIGH)):
        path = 'animation_data.nla_tracks["%s"].strips["%s"].strip_time' % (trk, stp)
        strip = ad.nla_tracks[trk].strips[stp]
        for frame, value in keys:
            strip.strip_time = value
            assert rig.keyframe_insert(data_path=path, frame=frame), (trk, frame)
    _set_linear(drv)
    n_fc = sum(len(cb.fcurves) for layer in drv.layers
               for st in layer.strips for cb in st.channelbags)
    assert n_fc == 4, n_fc

    assert meta.animation_data is None or meta.animation_data.action is None
    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 149
    bpy.context.scene.frame_set(113)
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    widgets = [c for c in bpy.data.collections if c.name.startswith("WGTS_")]
    print("WROTE %s armatures=2 asset_meshes=16 bones_rig=%d bones_meta=%d "
          "actions=%d nla_tracks=5 driver_fcurves=4 widget_collections=%d ui_texts=%d"
          % (out_path, len(rig.data.bones), len(meta.data.bones), len(bpy.data.actions),
             len(widgets), len(bpy.data.texts)))


if __name__ == "__main__":
    build(_args())