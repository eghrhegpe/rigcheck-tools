# -*- coding: utf-8 -*-
"""生成 NLA 混合模式 / 影响（influence）矩阵的真实 Blender 夹具。

复用 PassRig 生成器得到非 Rigify 全 XYZ 的 18 骨 BlendArm（7 网格），配 2 个 Action：
  - `blend_base`：底层 NLA Track `base_track` / Strip `base_strip`，REPLACE、influence=1.0，
    驱动左臂（与 mod 重叠）与左腿（base 独占）；
  - `blend_mod`：上层 NLA Track `mod_track` / Strip `mod_strip`，默认 ADD，
    驱动左臂（与 base 重叠）与右侧手臂（mod 独占）；
    `use_animated_influence=True`，影响曲线写在 Strip 自身的 F-Curve 集合
    `mod_strip.fcurves["influence"]`（Blender 5.2 的 Strip 本地曲线，而非 active Action），
    LINEAR 键控的非线性影响曲线：
      帧 1/9/17/25 -> 影响 0.15 / 0.85 / 0.30 / 0.70

两个 Strip 都显式 `use_sync_length=True`、`frame_start=1`、`frame_end=25`、
`action_frame_start=1`、`action_frame_end=25`、`extrapolation=HOLD`；
默认场景帧 9，场景范围 1..25。

用法：
  blender -b --factory-startup --python-exit-code 1 \
      -P fixtures/make_nla_blend_fixture.py -- --out /tmp/nla_blend.blend
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import make_bind_flow_pass_fixture as base  # noqa: E402
import make_euler_action_fixture as efixture  # noqa: E402

OVERLAP_BONES = ("DEF-upper_arm.L", "DEF-forearm.L")
BASE_ONLY_BONES = ("DEF-thigh.L", "DEF-shin.L", "DEF-foot.L")
MOD_ONLY_BONES = ("DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R")
BASE_BONES = OVERLAP_BONES + BASE_ONLY_BONES
MOD_BONES = OVERLAP_BONES + MOD_ONLY_BONES

INFLUENCE_KEYS = ((1.0, 0.15), (9.0, 0.85), (17.0, 0.30), (25.0, 0.70))


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--out" in argv:
        return argv[argv.index("--out") + 1]
    return os.path.join(HERE, "nla_blend_fixture.blend")


def _write_influence_curve(strip, keys):
    """在 Strip 本地 F-Curve 集合写入 influence 曲线（Blender 5.2：开启 Animated Influence
    会自动创建 `strip.fcurves["influence"]` 及一个默认键，需要清空后重写）。"""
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


def _new_strip(track, strip_name, action, arm):
    strip = track.strips.new(strip_name, 1, action)
    slot = efixture._slot_for(arm, action)
    if slot is not None and hasattr(strip, "action_slot"):
        strip.action_slot = slot
    strip.frame_start = 1.0
    strip.action_frame_start = 1.0
    strip.action_frame_end = 25.0
    strip.frame_end = 25.0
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


def build(out_path):
    base.build(out_path)
    arm = bpy.data.objects["PassRig"]
    arm.name = "BlendArm"
    arm.data.name = "BlendArmData"
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    bpy.context.view_layer.objects.active = arm

    for bones in (OVERLAP_BONES, BASE_ONLY_BONES, MOD_ONLY_BONES):
        missing = [b for b in bones if b not in arm.pose.bones]
        assert not missing, "fixture bone missing: %s" % missing

    old = bpy.data.actions.get("walk_fixture")
    if old is not None:
        bpy.data.actions.remove(old)
    if arm.animation_data is not None:
        arm.animation_data_clear()
    efixture._clear(arm)

    a_base = efixture._make_euler_action(arm, "blend_base", 0.30, 1, BASE_BONES,
                                         key_location=True)
    a_mod = efixture._make_euler_action(arm, "blend_mod", 0.15, 3, MOD_BONES,
                                        key_location=True)

    ad = arm.animation_data or arm.animation_data_create()
    ad.action = None
    ad.use_nla = True

    t_base = ad.nla_tracks.new()
    t_base.name = "base_track"
    _new_strip(t_base, "base_strip", a_base, arm)
    t_base.mute = False

    t_mod = ad.nla_tracks.new()
    t_mod.name = "mod_track"
    s_mod = _new_strip(t_mod, "mod_strip", a_mod, arm)
    s_mod.blend_type = "ADD"
    s_mod.influence = 0.5
    s_mod.use_animated_influence = True
    t_mod.mute = False

    fc = _write_influence_curve(s_mod, INFLUENCE_KEYS)
    n_kp = len(fc.keyframe_points)
    assert n_kp == len(INFLUENCE_KEYS), n_kp
    ad.action = None

    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 25
    bpy.context.scene.frame_set(9)
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("WROTE %s armatures=1 meshes=%d bones=%d actions=2 nla_tracks=2 "
          "animated_influence=True"
          % (out_path, len(meshes), len(arm.data.bones)))


if __name__ == "__main__":
    build(_args())