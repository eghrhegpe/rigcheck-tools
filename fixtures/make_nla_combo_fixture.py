# -*- coding: utf-8 -*-
"""生成 NLA 复杂组合夹具 ComboArm（Auto Blend + 多轨时间/影响）。

复用 PassRig 得到 18 骨全 XYZ 的 ComboArm（7 网格），5 条 NLA Track：
  - 时间栈（默认启用，场景 101..149）：
    * `layer_base_track/layer_base_strip`：REPLACE，静态时间 1..25，
      strip_time LINEAR 键 101/113/125/137/149 -> 1/7/13/19/25；
    * `layer_mid_track/layer_mid_strip`：REPLACE + Animated Influence + Cyclic
      Animated Strip Time，strip_time 键 101/113/125/137/149 -> 3/11/25/37/49；
      influence 局部曲线 LINEAR 键 101/113/125/137/149 -> 0.75/0.25/0.90/0.50/0.15；
    * `layer_top_track/layer_top_strip`：ADD + Animated Influence +
      Animated Strip Time，strip_time 键 101/113/125/137/149 -> 1/5.5/17.5/21/25；
      influence 局部曲线 LINEAR 键 101/113/125/137/149 -> 0.20/0.80/0.35/0.90/0.60；
  - 自动混合栈（默认 mute，场景 1..18）：
    * `auto_low_track/auto_low_strip`：REPLACE，场景 1..13，Action 帧 1..13；
    * `auto_high_track/auto_high_strip`：ADD，场景 8..18，Action 帧 1..11；
    两条 Strip 都开 use_auto_blend；每条各自按跨轨重叠计算 blend_in/out，
    两条同开时 Blender 5.2 生成 5 帧对称交叉淡入。
  - active Action `combo_driver` 仅含三条 Strip 的 strip_time F-Curve。

用法：
  blender -b --factory-startup --python-exit-code 1 \
      -P fixtures/make_nla_combo_fixture.py -- --out /tmp/nla_combo.blend
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import make_bind_flow_pass_fixture as base  # noqa: E402
import make_euler_action_fixture as efixture  # noqa: E402

OVERLAP = ("DEF-upper_arm.L", "DEF-forearm.L")
BASE_ONLY = ("DEF-thigh.L", "DEF-shin.L", "DEF-foot.L")
MID_ONLY = ("DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R")
TOP_ONLY = ("DEF-spine.003", "DEF-spine.004", "DEF-spine.005", "DEF-spine.006")
BASE_BONES = OVERLAP + BASE_ONLY
MID_BONES = OVERLAP + MID_ONLY
TOP_BONES = OVERLAP + TOP_ONLY

BASE_TIME = ((101.0, 1.0), (113.0, 7.0), (125.0, 13.0), (137.0, 19.0), (149.0, 25.0))
MID_TIME = ((101.0, 3.0), (113.0, 11.0), (125.0, 25.0), (137.0, 37.0), (149.0, 49.0))
TOP_TIME = ((101.0, 1.0), (113.0, 5.5), (125.0, 17.5), (137.0, 21.0), (149.0, 25.0))
MID_INFL = ((101.0, 0.75), (113.0, 0.25), (125.0, 0.90), (137.0, 0.50), (149.0, 0.15))
TOP_INFL = ((101.0, 0.20), (113.0, 0.80), (125.0, 0.35), (137.0, 0.90), (149.0, 0.60))

TIME_TRACKS = ("layer_base_track", "layer_mid_track", "layer_top_track")
AUTO_TRACKS = ("auto_low_track", "auto_high_track")


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--out" in argv:
        return argv[argv.index("--out") + 1]
    return os.path.join(HERE, "nla_combo_fixture.blend")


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


def _new_strip(track, name, action, arm, frame_start, frame_end,
               action_start, action_end, blend="REPLACE", auto_blend=False,
               mute=False):
    strip = track.strips.new(name, int(round(frame_start)), action)
    slot = efixture._slot_for(arm, action)
    if slot is not None and hasattr(strip, "action_slot"):
        strip.action_slot = slot
    strip.use_sync_length = False
    strip.blend_type = blend
    strip.extrapolation = "HOLD"
    strip.use_reverse = False
    strip.repeat = 1.0
    strip.action_frame_start = float(action_start)
    strip.action_frame_end = float(action_end)
    strip.scale = 1.0
    strip.frame_start = float(frame_start)
    strip.frame_end = float(frame_end)
    strip.influence = 1.0
    strip.use_auto_blend = bool(auto_blend)
    strip.blend_in = 0.0
    strip.blend_out = 0.0
    strip.use_animated_influence = False
    strip.use_animated_time = False
    strip.use_animated_time_cyclic = False
    strip.mute = bool(mute)
    return strip


def _add_action(arm, name, amp, phase, bones):
    return efixture._make_euler_action(arm, name, amp, phase, bones, key_location=True)


def build(out_path):
    base.build(out_path)
    arm = bpy.data.objects["PassRig"]
    arm.name = "ComboArm"
    arm.data.name = "ComboArmData"
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    bpy.context.view_layer.objects.active = arm
    for bones in (OVERLAP, BASE_ONLY, MID_ONLY, TOP_ONLY):
        missing = [b for b in bones if b not in arm.pose.bones]
        assert not missing, "fixture bone missing: %s" % missing

    old = bpy.data.actions.get("walk_fixture")
    if old is not None:
        bpy.data.actions.remove(old)
    if arm.animation_data is not None:
        arm.animation_data_clear()
    efixture._clear(arm)

    acts = {
        "auto_low": _add_action(arm, "combo_auto_low", 0.28, 0, BASE_BONES),
        "auto_high": _add_action(arm, "combo_auto_high", 0.18, 3, MID_BONES),
        "base": _add_action(arm, "combo_layer_base", 0.30, 1, BASE_BONES),
        "mid": _add_action(arm, "combo_layer_mid", 0.22, 2, MID_BONES),
        "top": _add_action(arm, "combo_layer_top", 0.16, 4, TOP_BONES),
    }

    ad = arm.animation_data or arm.animation_data_create()
    ad.action = None
    ad.use_nla = True

    # 注意求值顺序：先建底层，再建上层；auto 默认 mute。
    t_base = ad.nla_tracks.new()
    t_base.name = "layer_base_track"
    s_base = _new_strip(t_base, "layer_base_strip", acts["base"], arm,
                        101, 149, 1, 25, blend="REPLACE")
    s_base.use_animated_time = True
    t_base.mute = False

    t_mid = ad.nla_tracks.new()
    t_mid.name = "layer_mid_track"
    s_mid = _new_strip(t_mid, "layer_mid_strip", acts["mid"], arm,
                       101, 149, 1, 25, blend="REPLACE")
    s_mid.use_animated_time = True
    s_mid.use_animated_time_cyclic = True
    _write_influence_curve(s_mid, MID_INFL)
    t_mid.mute = False

    t_top = ad.nla_tracks.new()
    t_top.name = "layer_top_track"
    s_top = _new_strip(t_top, "layer_top_strip", acts["top"], arm,
                       101, 149, 1, 25, blend="ADD")
    s_top.use_animated_time = True
    _write_influence_curve(s_top, TOP_INFL)
    t_top.mute = False

    t_low = ad.nla_tracks.new()
    t_low.name = "auto_low_track"
    s_low = _new_strip(t_low, "auto_low_strip", acts["auto_low"], arm,
                       1, 13, 1, 13, blend="REPLACE", auto_blend=True)
    t_low.mute = True

    t_high = ad.nla_tracks.new()
    t_high.name = "auto_high_track"
    s_high = _new_strip(t_high, "auto_high_strip", acts["auto_high"], arm,
                        8, 18, 1, 11, blend="ADD", auto_blend=True)
    t_high.mute = True
    assert abs(float(s_low.frame_end) - 13.0) < 1e-4, s_low.frame_end
    assert abs(float(s_high.frame_start) - 8.0) < 1e-4, s_high.frame_start
    assert abs(float(s_high.frame_end) - 18.0) < 1e-4, s_high.frame_end

    drv = bpy.data.actions.new("combo_driver")
    drv.use_fake_user = True
    dslot = drv.slots.new(id_type="OBJECT", name=arm.name)
    ad.action = drv
    ad.action_slot = dslot
    paths = (
        ("layer_base_track", "layer_base_strip", BASE_TIME),
        ("layer_mid_track", "layer_mid_strip", MID_TIME),
        ("layer_top_track", "layer_top_strip", TOP_TIME),
    )
    for trk, stp, keys in paths:
        path = ('animation_data.nla_tracks["%s"].strips["%s"].strip_time' % (trk, stp))
        strip = ad.nla_tracks[trk].strips[stp]
        for frame, value in keys:
            strip.strip_time = value
            assert arm.keyframe_insert(data_path=path, frame=frame), (trk, frame)
    _set_linear(drv)
    n_fc = sum(len(cb.fcurves) for layer in drv.layers
               for st in layer.strips for cb in st.channelbags)
    assert n_fc == 3, n_fc

    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 149
    bpy.context.scene.frame_set(113)
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("WROTE %s armatures=1 meshes=%d bones=%d actions=6 nla_tracks=5 "
          "auto_blend_tracks=2 animated_time_tracks=3 animated_influence_tracks=2 "
          "cyclic_track=1"
          % (out_path, len(meshes), len(arm.data.bones)))


if __name__ == "__main__":
    build(_args())