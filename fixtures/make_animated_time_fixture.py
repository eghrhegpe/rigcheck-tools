# -*- coding: utf-8 -*-
"""生成 Animated Strip Time 非线性时间映射的真实 Blender 夹具。

复用 PassRig 生成器得到非 Rigify 全 XYZ 的 18 骨 AstArm（7 网格）：
  - `ast_walk`：NLA Strip `ast_time_strip` 引用的 Action（帧 1..25，覆盖全部 17 根运动骨）；
  - `ast_driver`：当前 active Action，仅含一条 F-Curve：
    `animation_data.nla_tracks["ast_time_track"].strips["ast_time_strip"].strip_time`，
    LINEAR 键控的非线性时间映射：
      场景 101/113/125/137/149 -> Action 帧 1/3/9/21/25
    （每 6 帧增量 1/1/3/3/6/6/2/2，明显不同于线性播放）。
  - NLA Track `ast_time_track` / Strip `ast_time_strip` 开启 use_animated_time，
    strip_time 由上述 active Action 驱动。

用法：
  blender -b --factory-startup --python-exit-code 1 \
      -P fixtures/make_animated_time_fixture.py -- --out /tmp/animated_time.blend
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import make_bind_flow_pass_fixture as base  # noqa: E402
import make_euler_action_fixture as efixture  # noqa: E402

STRIP_TIME_KEYS = ((101.0, 1.0), (113.0, 3.0), (125.0, 9.0),
                   (137.0, 21.0), (149.0, 25.0))
STRIP_TIME_PATH = ('animation_data.nla_tracks["ast_time_track"]'
                   '.strips["ast_time_strip"].strip_time')


def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--out" in argv:
        return argv[argv.index("--out") + 1]
    return os.path.join(HERE, "animated_time_fixture.blend")


def _set_linear(act):
    for layer in getattr(act, "layers", []) or []:
        for strip in getattr(layer, "strips", []) or []:
            for cb in getattr(strip, "channelbags", []) or []:
                for fc in cb.fcurves:
                    for k in fc.keyframe_points:
                        k.interpolation = "LINEAR"


def build(out_path):
    base.build(out_path)
    arm = bpy.data.objects["PassRig"]
    arm.name = "AstArm"
    arm.data.name = "AstArmData"
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    bpy.context.view_layer.objects.active = arm

    old = bpy.data.actions.get("walk_fixture")
    if old is not None:
        bpy.data.actions.remove(old)
    if arm.animation_data is not None:
        arm.animation_data_clear()
    efixture._clear(arm)

    moving = [b.name for b in arm.data.bones if b.name != "root"]
    walk = efixture._make_euler_action(arm, "ast_walk", 0.33, 2, moving,
                                       key_location=True)

    ad = arm.animation_data or arm.animation_data_create()
    ad.action = None
    ad.use_nla = True
    tr = ad.nla_tracks.new()
    tr.name = "ast_time_track"
    strip = tr.strips.new("ast_time_strip", 101, walk)
    slot = efixture._slot_for(arm, walk)
    if slot is not None and hasattr(strip, "action_slot"):
        strip.action_slot = slot
    strip.use_sync_length = False
    strip.action_frame_start = 1.0
    strip.action_frame_end = 25.0
    strip.scale = 1.0
    strip.repeat = 1.0
    strip.frame_start = 101.0
    strip.frame_end = 149.0
    strip.blend_type = "REPLACE"
    strip.extrapolation = "HOLD"
    strip.use_reverse = False
    strip.mute = False
    for attr, val in (("influence", 1.0), ("use_auto_blend", False),
                      ("blend_in", 0.0), ("blend_out", 0.0),
                      ("use_animated_influence", False),
                      ("use_animated_time", True),
                      ("use_animated_time_cyclic", False)):
        if hasattr(strip, attr):
            setattr(strip, attr, val)
    tr.mute = False
    assert abs(float(strip.frame_start) - 101.0) < 1e-4, strip.frame_start
    assert abs(float(strip.frame_end) - 149.0) < 1e-4, strip.frame_end

    drv = bpy.data.actions.new("ast_driver")
    drv.use_fake_user = True
    dslot = drv.slots.new(id_type="OBJECT", name=arm.name)
    ad.action = drv
    ad.action_slot = dslot
    for frame, value in STRIP_TIME_KEYS:
        strip.strip_time = value
        assert arm.keyframe_insert(data_path=STRIP_TIME_PATH, frame=frame)
    _set_linear(drv)
    n_fc = sum(len(cb.fcurves) for layer in drv.layers
               for st in layer.strips for cb in st.channelbags)
    assert n_fc == 1, n_fc

    bpy.context.scene.frame_start = 101
    bpy.context.scene.frame_end = 149
    bpy.context.scene.frame_set(119)
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=out_path)
    print("WROTE %s armatures=1 meshes=%d bones=%d actions=2 nla_tracks=1 "
          "animated_strip_time=True strip_span=101:149"
          % (out_path, len(meshes), len(arm.data.bones)))


if __name__ == "__main__":
    build(_args())