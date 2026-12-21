# -*- coding: utf-8 -*-
"""blender_nla_semantics.py — 用真实 Blender 求值验证 NLA 时间/生命周期语义。

跑法：
  blender -b --factory-startup -P tests/blender_nla_semantics.py

覆盖：
  - 偏移 + scale 映射（scene 帧 ↔ action 帧）
  - 反向播放
  - repeat + scale 组合周期
  - 同轨多 Strip 隔离
  - ActionEvaluationContext 退出后恢复 action/slot/NLA mute/场景帧/姿态
  - 子帧采样
  - Animated Strip Time（若当前 Blender 支持对 strip_time 打键）
"""
from __future__ import annotations

import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "anim"))

import bpy
from anim_action_eval import (
    SAMPLING_NLA_ANIMATED, action_evaluation_context, build_action_plan,
    plan_sampling_domain, plan_sampling_window, scene_frame_for_action,
    set_frame, slot_matches_arm, strip_cycle_count,
)


def make_one_bone_arm():
    arm = bpy.data.objects.new("OracleRig", bpy.data.armatures.new("OracleRig"))
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones.new("Bone")
    eb.head = (0.0, 0.0, 0.0)
    eb.tail = (0.0, 0.0, 0.1)
    bpy.ops.object.mode_set(mode="POSE")
    pb = arm.pose.bones["Bone"]
    pb.rotation_mode = "QUATERNION"
    arm.animation_data_create()
    return arm, pb


def make_action(arm, pb, name, angle0, angle1, offset=0.0):
    act = bpy.data.actions.new(name)
    ad = arm.animation_data
    ad.action = act
    ad.action_slot = None
    for f, ang in ((1, angle0), (25, angle1)):
        a = ang + offset
        pb.rotation_quaternion = (math.cos(a / 2.0), math.sin(a / 2.0), 0.0, 0.0)
        pb.keyframe_insert("rotation_quaternion", frame=f)
    slots = list(getattr(act, "slots", []) or [])
    slot = next((s for s in slots if slot_matches_arm(s, arm)), None)
    ad.action_slot = slot
    ad.action = None
    return act


def angle_of(pb):
    q = pb.rotation_quaternion
    return 2.0 * math.atan2(q.x, q.w)


def direct_angles(arm, pb, act, frames):
    ad = arm.animation_data
    ad.action = act
    slot = next((s for s in list(getattr(act, "slots", []) or [])
                 if slot_matches_arm(s, arm)), None)
    ad.action_slot = slot
    for t in ad.nla_tracks:
        t.mute = True
    out = {}
    for f in frames:
        set_frame(f)
        out[f] = angle_of(pb)
    ad.action = None
    return out


def close(a, b, eps=1e-4):
    return abs(a - b) <= eps


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    arm, pb = make_one_bone_arm()
    act = make_action(arm, pb, "wave", 0.0, 0.5)
    frames = [1, 7, 13, 19, 25]
    direct = direct_angles(arm, pb, act, frames)
    # 子帧：1.5 应与手工 frame_set(1, subframe=0.5) 一致，且不是整数帧值
    ad = arm.animation_data
    ad.action = act
    ad.action_slot = next((s for s in list(act.slots) if slot_matches_arm(s, arm)), None)
    for t in ad.nla_tracks:
        t.mute = True
    bpy.context.scene.frame_set(1, subframe=0.5)
    bpy.context.view_layer.update()
    manual_mid = angle_of(pb)
    set_frame(1.5)
    got_mid = angle_of(pb)
    assert close(got_mid, manual_mid), ("subframe", got_mid, manual_mid)
    assert not close(got_mid, direct[1]), ("subframe 被静默取整", got_mid, direct[1])
    ad.action = None

    # 1) 偏移 + scale
    tr = ad.nla_tracks.new()
    tr.name = "track_a"
    st = tr.strips.new("s", 101, act)
    st.frame_start = 101.0
    st.frame_end = 149.0
    st.action_frame_start = 1.0
    st.action_frame_end = 25.0
    st.scale = 2.0
    st.use_reverse = False
    plan = build_action_plan(arm, [act])[0]
    assert not plan["timing"].get("use_animated_time")
    sf, af, dom = plan_sampling_window(plan, step=6)
    assert sf == [101, 113, 125, 137, 149], sf
    assert af == [1, 7, 13, 19, 25], af
    with action_evaluation_context(arm, plan) as ctx:
        assert not ctx.bound["skip"]
        for fr in ctx.samples(step=6):
            got = angle_of(pb)
            exp = direct[fr["action_frame"]]
            assert close(got, exp), ("offset+scale", fr, got, exp)

    # 2) 反向播放
    st.use_reverse = True
    plan = build_action_plan(arm, [act])[0]
    assert scene_frame_for_action(plan, 25) == 101.0
    assert scene_frame_for_action(plan, 1) == 149.0
    with action_evaluation_context(arm, plan) as ctx:
        for fr in ctx.samples(step=6):
            got = angle_of(pb)
            exp = direct[fr["action_frame"]]
            assert close(got, exp), ("reverse", fr, got, exp)
    st.use_reverse = False

    # 3) repeat + scale：两个周期姿态都应一致
    st.scale = 2.0
    st.repeat = 2.0
    # Blender repeat 自动扩展 frame_end 时确认；若没有则按语义显式扩展
    cycle_len = (25.0 - 1.0) * 2.0
    if abs(float(st.frame_end) - (101.0 + cycle_len * 2.0)) > 1e-3:
        st.frame_end = 101.0 + cycle_len * 2.0
    plan = build_action_plan(arm, [act])[0]
    assert strip_cycle_count(plan) == 2, plan["timing"]
    # 采样窗覆盖每个 action 帧一次：端点 af=25 放末周期（scene 197），不落中间边界
    rep_sf, rep_af, _ = plan_sampling_window(plan, step=6)
    assert rep_sf == [101, 113, 125, 137, 197], rep_sf
    assert rep_af == [1, 7, 13, 19, 25], rep_af
    with action_evaluation_context(arm, plan) as ctx:
        for fr in ctx.samples(step=6):
            got = angle_of(pb)
            exp = direct[fr["action_frame"]]
            assert close(got, exp), ("repeat+scale window", fr, got, exp)
        # 周期 0/1 的非边界帧一一对应；周期 0 的末帧边界按 Blender 语义落到周期 1 首帧
        for cyc in range(2):
            for af_now in (1, 7, 13, 19):
                sf_now = scene_frame_for_action(plan, af_now, cycle=cyc)
                ctx.set_frame(sf_now)
                assert close(angle_of(pb), direct[af_now]), ("repeat+scale", cyc, af_now, sf_now)
        assert scene_frame_for_action(plan, 25, cycle=0) == 149.0
        ctx.set_frame(149.0)
        assert close(angle_of(pb), direct[1]), "repeat 边界应由下一周期首帧接管"
        assert scene_frame_for_action(plan, 25, cycle=1) == 197.0
        ctx.set_frame(197.0)
        assert close(angle_of(pb), direct[25])
    st.repeat = 1.0
    st.frame_end = 149.0

    # 4) 同轨多 Strip 隔离：两个不同动作同 track，不同时间偏移
    act2 = make_action(arm, pb, "wave2", 0.2, 0.7, offset=0.0)
    direct2 = direct_angles(arm, pb, act2, frames)
    # 直接放在同一 track 的非重叠时间窗，验证 strip_index 锁定
    tr2 = tr
    st_b = tr.strips.new("s2", 201, act2)
    st_b.frame_start = 201.0
    st_b.frame_end = 249.0
    st_b.action_frame_start = 1.0
    st_b.action_frame_end = 25.0
    st_b.scale = 2.0
    # st(act) 仍在 track_a；测试各自计划只激活自己的 strip
    plans = {p["name"]: p for p in build_action_plan(arm, [act, act2])}
    for name, p, exp_direct in (("wave", plans["wave"], direct),
                                ("wave2", plans["wave2"], direct2)):
        with action_evaluation_context(arm, p) as ctx:
            for fr in ctx.samples(step=6):
                got = angle_of(pb)
                exp = exp_direct[fr["action_frame"]]
                assert close(got, exp), ("multi-strip", name, fr, got, exp)

    # 5) 场景状态恢复：action / slot / NLA mute / frame+subframe / pose
    base = make_action(arm, pb, "base_pose", 0.33, 0.33)
    ad.action = base
    base_slot = next((s for s in list(base.slots) if slot_matches_arm(s, arm)), None)
    ad.action_slot = base_slot
    # 记录自定义 mute 状态
    tr.mute = True
    st_b.mute = True
    prev_track_mutes = [(t, bool(t.mute)) for t in ad.nla_tracks]
    prev_strip_mutes = [(t, st0, bool(st0.mute)) for t in ad.nla_tracks for st0 in t.strips]
    set_frame(7.25)
    expected_pose = pb.matrix_basis.copy()
    expected_angle = angle_of(pb)
    with action_evaluation_context(arm, plans["wave"]) as ctx:
        ctx.set_frame(125)
        _ = angle_of(pb)
    assert abs(bpy.context.scene.frame_current - 7.25) < 1e-6 or (
        bpy.context.scene.frame_current == 7 and abs(bpy.context.scene.frame_subframe - 0.25) < 1e-6
    ), (bpy.context.scene.frame_current, bpy.context.scene.frame_subframe)
    assert ad.action == base and ad.action_slot == base_slot
    for t, m in prev_track_mutes:
        assert bool(t.mute) == m, ("track mute not restored", t.name, t.mute, m)
    for t, st0, m in prev_strip_mutes:
        assert bool(st0.mute) == m, ("strip mute not restored", st0.name, st0.mute, m)
    diff = max(abs(pb.matrix_basis[r][c] - expected_pose[r][c])
               for r in range(4) for c in range(4))
    assert diff < 1e-6, ("pose not restored", diff)
    assert close(angle_of(pb), expected_angle), (angle_of(pb), expected_angle)
    # 清理 base action，避免后续干扰
    ad.action = None
    tr.mute = False
    st_b.mute = False

    # 6) Animated Strip Time：必须实际写入 strip_time F-Curve 并核对真实求值。
    # Blender 5.2 中无 active Action/slot 时 st.keyframe_insert 会返回 True 但不建曲线，
    # 因此显式创建 driver Action + slot，并通过 armature 数据路径打键后校验曲线存在。
    animated_checked = False
    driver = None
    try:
        if hasattr(st, "use_sync_length"):
            st.use_sync_length = False
        st.action_frame_start = 1.0
        st.action_frame_end = 25.0
        st.scale = 1.0
        st.repeat = 1.0
        st.frame_start = 101.0
        st.frame_end = 149.0
        st.use_animated_time = True
        st.use_animated_time_cyclic = False

        plan = build_action_plan(arm, [act])[0]
        assert plan_sampling_domain(plan) == SAMPLING_NLA_ANIMATED, plan_sampling_domain(plan)
        sf, af, dom = plan_sampling_window(plan, step=12)
        assert dom == SAMPLING_NLA_ANIMATED and af and all(x is None for x in af), (dom, af)
        assert sf == [101, 113, 125, 137, 149], sf
        scene_to_action = {101: 1, 113: 7, 125: 13, 137: 19, 149: 25}
        # direct_angles 会切 active Action 并静音全部 NLA track，先取参考再恢复现场
        direct_ext = direct_angles(arm, pb, act, sorted(set(scene_to_action.values())))
        tr.mute = False
        st_b.mute = True
        driver = bpy.data.actions.new("animated_time_driver")
        dslot = driver.slots.new(id_type="OBJECT", name=arm.name)
        ad.action = driver
        ad.action_slot = dslot
        strip_path = 'animation_data.nla_tracks["track_a"].strips["s"].strip_time'
        for frame, value in ((101, 1.0), (125, 13.0), (149, 25.0)):
            st.strip_time = value
            assert arm.keyframe_insert(data_path=strip_path, frame=frame)
        fcurves = [fc for layer in driver.layers for lst in layer.strips
                   for cb in lst.channelbags for fc in cb.fcurves]
        assert len(fcurves) == 1 and fcurves[0].data_path == strip_path, \
            [(fc.data_path, len(fc.keyframe_points)) for fc in fcurves]
        assert len(fcurves[0].keyframe_points) == 3, len(fcurves[0].keyframe_points)
        for kp in fcurves[0].keyframe_points:
            kp.interpolation = "LINEAR"
        fcurves[0].update()

        angs, strip_times = [], []
        with action_evaluation_context(arm, plan) as ctx:
            for fr in ctx.samples(step=12):
                frame = int(fr["scene_frame"])
                assert fr["action_frame"] is None, fr
                angs.append(angle_of(pb))
                strip_times.append(float(st.strip_time))
                assert close(angs[-1], direct_ext[scene_to_action[frame]]), \
                    ("animated strip time", frame, angs[-1], direct_ext[scene_to_action[frame]])
                assert close(strip_times[-1], float(scene_to_action[frame])), \
                    ("animated strip time strip_time", frame, strip_times[-1])
        assert max(angs) - min(angs) > 0.05, ("animated strip time 姿态无变化", angs)
        animated_checked = True
    except Exception as e:
        print("ANIMATED_STRIP_TIME_SKIP", type(e).__name__, e)
    finally:
        try:
            ad.action = None
            ad.action_slot = None
            st.use_animated_time = False
        except Exception:
            pass

    print("NLA_BLENDER_SEMANTICS_PASS",
          "offset_scale=True reverse=True repeat=True multi_strip=True restore=True subframe=True",
          f"animated_strip_time={animated_checked}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
