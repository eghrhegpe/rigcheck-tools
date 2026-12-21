# -*- coding: utf-8 -*-
"""动画动作执行/形变度量契约测试：三探针共用 anim_action_eval 单源。"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from anim.anim_action_eval import (  # noqa: E402
    SAMPLING_ACTION_LOCAL, SAMPLING_NLA_ANIMATED, SAMPLING_NLA_SCENE,
    action_window, build_action_plan, edge_length_ratio, iter_plan_frames,
    measure_edge_deform, measure_edge_metrics, nla_references,
    plan_sampling_domain, plan_sampling_window, scene_frame_for_action,
    slot_matches_arm, strip_cycle_count,
)


class _Act:
    def __init__(self, name="walk_ik", rng=(0.0, 24.0), slots=()):
        self.name = name
        self.frame_range = rng
        self.slots = list(slots)


class _Slot:
    def __init__(self, identifier=None, target_id=None):
        self.identifier = identifier
        self.target_id = target_id


class _Strip:
    def __init__(self, act, name="strip", mute=False, action_slot=None,
                 frame_start=1.0, frame_end=24.0, action_frame_start=1.0,
                 action_frame_end=24.0, repeat=1.0, scale=1.0, use_reverse=False):
        self.action = act
        self.name = name
        self.mute = mute
        self.action_slot = action_slot
        self.frame_start = frame_start
        self.frame_end = frame_end
        self.action_frame_start = action_frame_start
        self.action_frame_end = action_frame_end
        self.repeat = repeat
        self.scale = scale
        self.extrapolation = "HOLD"
        self.blend_type = "REPLACE"
        self.use_reverse = use_reverse


class _Track:
    def __init__(self, name, strips, mute=False):
        self.name = name
        self.strips = strips
        self.mute = mute


class _AD:
    def __init__(self, tracks):
        self.nla_tracks = tracks
        self.action = None


class _Arm:
    def __init__(self, tracks):
        self.name = "DEF_Rig"
        self.animation_data = _AD(tracks)


def test_action_window_rounds_and_steps():
    frames, f0, f1 = action_window(_Act(rng=(1.4, 10.6)), step=3)
    assert (f0, f1) == (1, 11)
    assert frames == [1, 4, 7, 10], frames
    frames, _, _ = action_window(_Act(rng=(0.0, 2.0)), step=0)
    assert frames == [0, 1, 2], frames


def test_build_action_plan_keeps_all_nla_refs_and_flags_ambiguity():
    act = _Act("walk_ik", slots=["OB_DEF_Rig"])
    t1 = _Track("old_track", [_Strip(act, "s1")], mute=False)
    t2 = _Track("walk_ik", [_Strip(act, "s2")], mute=True)
    arm = _Arm([t1, t2])
    refs = nla_references(arm)
    assert len(refs["walk_ik"]) == 2
    plan = build_action_plan(arm, [act])[0]
    assert plan["in_nla"] is True
    assert plan["ambiguous"] is True
    assert plan["tracks"] == ["old_track", "walk_ik"]
    assert len(plan["refs"]) == 2
    # 同名 track 优先（确定性选路）
    assert plan["track"] == "walk_ik"
    # 无 NLA 的动作是 direct 计划，不误报歧义
    direct = build_action_plan(arm, [_Act("idle")])[0]
    assert direct["in_nla"] is False and direct["ambiguous"] is False and direct["refs"] == []


def test_nla_multiref_same_action_timing_and_slot_ownership():
    act = _Act("walk_ik", slots=["OBOTHER"])
    # 1) 同一 Action 被两条 NLA Track 引用
    s1 = _Strip(act, "early", frame_start=1, frame_end=24,
                action_frame_start=1, action_frame_end=24, repeat=1, scale=1)
    s2 = _Strip(act, "late", frame_start=100, frame_end=123,
                action_frame_start=1, action_frame_end=24, repeat=2, scale=0.5)
    arm = _Arm([_Track("track_a", [s1]), _Track("track_b", [s2])])
    refs = nla_references(arm)["walk_ik"]
    assert len(refs) == 2
    assert refs[0]["timing"]["frame_start"] == 1 and refs[1]["timing"]["frame_start"] == 100
    plan = build_action_plan(arm, [act])[0]
    assert plan["ambiguous"] is True and len(plan["tracks"]) == 2
    assert plan["track"] == "track_a"
    # 2) 两个 Strip 的时间偏移/范围不同，计划完整保留所选 timing 且标记 timing_differs
    assert plan["timing_differs"] is True
    assert plan["timing"]["frame_start"] == 1 and plan["timing"]["repeat"] == 1
    assert refs[1]["timing"]["repeat"] == 2 and refs[1]["timing"]["scale"] == 0.5
    # 同一 Track 内两个 Strip 引用同一 Action 也要保留 strip_index
    same_track = _Arm([_Track("track_a", [s1, s2])])
    plan2 = build_action_plan(same_track, [act])[0]
    assert plan2["strip_index"] == 0 and len(plan2["refs"]) == 2
    assert plan2["refs"][1]["strip_index"] == 1 and plan2["timing_differs"] is True
    # 3) Action Slot 不属于当前 Armature
    bad_slot = _Slot("OBCamera_Showcase")
    ok_slot = _Slot("OBDEF_Rig")
    assert slot_matches_arm(bad_slot, arm) is False
    assert slot_matches_arm(ok_slot, arm) is True
    assert slot_matches_arm(None, arm) is True
    bad_arm = _Arm([_Track("track_a", [_Strip(act, action_slot=bad_slot)])])
    bad_plan = build_action_plan(bad_arm, [act])[0]
    assert bad_plan["slot"] == "OBCamera_Showcase"
    assert bad_plan["slot_matches_arm"] is False


def test_plan_sampling_window_maps_nla_scene_and_preserves_action_local():
    act = _Act("walk_ik", rng=(1, 25))
    strip = _Strip(act, frame_start=101, frame_end=149,
                   action_frame_start=1, action_frame_end=25, scale=2.0)
    arm = _Arm([_Track("track_a", [strip])])
    plan = build_action_plan(arm, [act])[0]
    assert plan_sampling_domain(plan) == SAMPLING_NLA_SCENE
    scene_frames, action_frames, domain = plan_sampling_window(plan, step=2)
    assert domain == SAMPLING_NLA_SCENE
    assert action_frames == list(range(1, 26, 2))
    assert scene_frames == [101 + (af - 1) * 2 for af in action_frames]
    assert scene_frame_for_action(plan, 25) == 149.0
    # 无 NLA 的直接动作必须是 action-local，不得被 scene 映射污染
    direct_plan = build_action_plan(arm, [_Act("idle", rng=(1, 10))])[0]
    assert plan_sampling_domain(direct_plan) == SAMPLING_ACTION_LOCAL
    sf2, af2, dom2 = plan_sampling_window(direct_plan, step=3)
    assert dom2 == SAMPLING_ACTION_LOCAL and sf2 == af2 == [1, 4, 7, 10]
    # 反向播放按 action_frame_end 反向映射
    rev = _Strip(act, frame_start=101, frame_end=149, action_frame_start=1,
                 action_frame_end=25, scale=2.0, use_reverse=True)
    rplan = build_action_plan(_Arm([_Track("track_a", [rev])]), [act])[0]
    assert scene_frame_for_action(rplan, 1) == 149.0
    assert scene_frame_for_action(rplan, 25) == 101.0


def test_nla_repeat_and_animated_strip_time_domain():
    act = _Act("walk_ik", rng=(1, 25))
    strip = _Strip(act, frame_start=101, frame_end=197,
                   action_frame_start=1, action_frame_end=25, scale=2.0, repeat=2.0)
    plan = build_action_plan(_Arm([_Track("track_a", [strip])]), [act])[0]
    assert strip_cycle_count(plan) == 2
    # 周期 0 非边界帧按周期偏移；边界末帧由下一周期首帧接管
    assert scene_frame_for_action(plan, 7, cycle=0) == 113.0
    assert scene_frame_for_action(plan, 7, cycle=1) == 161.0
    assert scene_frame_for_action(plan, 25, cycle=0) == 149.0
    assert scene_frame_for_action(plan, 25, cycle=1) == 197.0
    sf, af, dom = plan_sampling_window(plan, step=6)
    assert dom == SAMPLING_NLA_SCENE
    assert af == [1, 7, 13, 19, 25]
    # 端点 25 放末周期，避免中间周期边界被折叠
    assert sf == [101, 113, 125, 137, 197], sf
    # Animated Strip Time：不可解析反推，采样整个 Strip 场景窗
    anim_strip = _Strip(act, frame_start=101, frame_end=149,
                        action_frame_start=1, action_frame_end=25,
                        scale=2.0)
    anim_strip.use_animated_time = True
    astrip_plan = build_action_plan(_Arm([_Track("track_a", [anim_strip])]), [act])[0]
    assert plan_sampling_domain(astrip_plan) == SAMPLING_NLA_ANIMATED
    sf2, af2, dom2 = plan_sampling_window(astrip_plan, step=12)
    assert dom2 == SAMPLING_NLA_ANIMATED
    assert sf2 == [101, 113, 125, 137, 149] and af2 == [None] * 5
    try:
        scene_frame_for_action(astrip_plan, 7)
    except ValueError:
        pass
    else:
        raise AssertionError("Animated Strip Time 不应解析反推成功")


def test_iter_plan_frames_is_pure_and_callers_set_frame_explicitly():
    act = _Act("walk_ik", rng=(1, 25))
    strip = _Strip(act, frame_start=101, frame_end=149,
                   action_frame_start=1, action_frame_end=25, scale=2.0)
    plan = build_action_plan(_Arm([_Track("track_a", [strip])]), [act])[0]
    recs = list(iter_plan_frames(plan, step=2))
    assert len(recs) == 13
    assert recs[0] == {"scene_frame": 101, "action_frame": 1, "domain": SAMPLING_NLA_SCENE}
    # Animated Strip Time 没有解析 action_frame，iter 必须保留 None 而不是 int(None)
    astrip = _Strip(act, frame_start=101, frame_end=149,
                    action_frame_start=1, action_frame_end=25, scale=1.0)
    astrip.use_animated_time = True
    aplan = build_action_plan(_Arm([_Track("track_a", [astrip])]), [act])[0]
    arecs = list(iter_plan_frames(aplan, step=12))
    assert [r["scene_frame"] for r in arecs] == [101, 113, 125, 137, 149]
    assert [r["action_frame"] for r in arecs] == [None] * 5
    assert all(r["domain"] == SAMPLING_NLA_ANIMATED for r in arecs)
    # iter_plan_frames 不得内部 set_frame：list() 会提前把场景推到末帧，导致全帧测同一姿态
    mod_src = (HERE / "core" / "anim_action_eval.py").read_text(encoding="utf-8")
    tree = ast.parse(mod_src)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "iter_plan_frames")
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Name) and n.func.id == "set_frame"]
    assert not calls, "iter_plan_frames 内部存在 set_frame 调用"
    for rel in ("anim/anim_probe.py", "anim/anim_defect_export.py",
                "anim/anim_rot_probe.py", "legacy/bone_dump.py"):
        src = (HERE / rel).read_text(encoding="utf-8")
        assert "set_frame(" in src, rel


def test_measure_edge_deform_shared_metrics():
    rest = np.array([0.100, 0.200, 0.300])
    posed = np.array([0.110, 0.185, 0.300])
    gate = 9.0  # mm
    m = measure_edge_deform(rest, posed, gate, top_n=2)
    # 绝对增量：10mm、15mm、0mm；压缩也算正
    assert np.allclose(m["delta"], [10.0, 15.0, 0.0])
    assert abs(m["max_mm"] - 15.0) < 1e-9
    assert abs(m["p95_mm"] - float(np.percentile([10.0, 15.0, 0.0], 95))) < 1e-9
    assert m["over_count"] == 2
    assert m["over_indices"].tolist() == [0, 1]
    assert len(m["worst_edges"]) == 2
    assert m["worst_edges"][0][0] == 1 and abs(m["worst_edges"][0][1] - 15.0) < 1e-9
    assert m["worst_edges"][1][0] == 0 and abs(m["worst_edges"][1][1] - 10.0) < 1e-9
    ratio = edge_length_ratio(rest, posed)
    assert np.allclose(ratio, [1.1, 0.925, 1.0])
    raw = measure_edge_metrics(rest, posed)
    assert raw["edge_count"] == 3 and raw["gate"] is None
    assert raw["over_count"] == 0 and np.allclose(raw["delta_mm"], [10.0, 15.0, 0.0])
    assert abs(raw["max_ratio"] - 1.1) < 1e-9
    assert abs(raw["p99_ratio"] - float(np.percentile(ratio, 99))) < 1e-9
    raw_gate = measure_edge_metrics(rest, posed, gate=gate, top_n=2)
    assert raw_gate["over_count"] == 2 and raw_gate["worst_edges"][0][0] == 1
    try:
        edge_length_ratio([1.0], [1.0, 2.0])
    except ValueError:
        pass
    else:
        raise AssertionError("边长比口径也应校验形状")
    empty = measure_edge_deform([], [], gate)
    assert empty["max_mm"] == 0.0 and empty["over_count"] == 0 and empty["worst_edges"] == []
    try:
        measure_edge_deform([1.0], [1.0, 2.0], gate)
    except ValueError:
        pass
    else:
        raise AssertionError("形状不一致应抛 ValueError")


def test_three_probes_use_shared_action_and_metric_layer():
    probe = (HERE / "anim/anim_probe.py").read_text(encoding="utf-8")
    defect = (HERE / "anim/anim_defect_export.py").read_text(encoding="utf-8")
    fw = (HERE / "pose/pose_frame_worst.py").read_text(encoding="utf-8")
    rot = (HERE / "anim/anim_rot_probe.py").read_text(encoding="utf-8")
    for src in (probe, defect, fw):
        assert "build_action_plan(" in src
        assert "prepare_action(" in src or "action_evaluation_context(" in src
    # 探针/缺陷导出/旋转探针/骨骼 dump 必须用生命周期上下文恢复场景状态
    for src in (probe, defect, rot,
                (HERE / "legacy/bone_dump.py").read_text(encoding="utf-8")):
        assert "action_evaluation_context(" in src
    for src in (probe, defect, rot):
        assert "iter_plan_frames(" in src
    for src in (probe, defect, fw):
        assert "measure_edge_deform(" in src
    clip = (HERE / "core/anim_clip_suite.py").read_text(encoding="utf-8")
    assert "measure_edge_metrics(" in clip and "l1 / L0k" not in clip
    for src in (probe, defect, fw, rot):
        assert "nla_action_map(" not in src
        assert "solo_action(" not in src
        assert "bind_action(" not in src
    # 逐帧切帧统一走 action_eval，不再各自 frame_set + update
    assert "scene.frame_set(" not in probe and "scene.frame_set(" not in defect
    assert "scene.frame_set(" not in fw and "scene.frame_set(" not in rot
    # 旧 bone_dump 也已迁到共享层，riglib 里不再保留第二套 NLA 绑定实现
    legacy = (HERE / "legacy/bone_dump.py").read_text(encoding="utf-8")
    for token in ("build_action_plan(", "action_evaluation_context(", "iter_plan_frames("):
        assert token in legacy
    assert "nla_action_map(" not in legacy and "solo_action(" not in legacy
    assert "scene.frame_set(" not in legacy
    riglib_src = (HERE / "riglib.py").read_text(encoding="utf-8")
    assert "def nla_action_map(" not in riglib_src and "def solo_action(" not in riglib_src


def test_clip_suite_has_main_guard_and_pose_probe_imports_package():
    clip = (HERE / "core/anim_clip_suite.py").read_text(encoding="utf-8")
    pose = (HERE / "pose/pose_foot_roll_probe.py").read_text(encoding="utf-8")
    assert 'if __name__ == "__main__":\n    main()' in clip
    assert 'spec_from_file_location' not in pose
    assert 'from core import anim_clip_suite as m' in pose
    assert 'out_path = argv[0] if argv else None' in clip
    # 模块级不做场景/CLI 副作用：初始化必须在显式 init_scene()/main() 内
    assert "\n_scope = _load_scope()" not in clip
    assert "\nargv = sys.argv" not in clip
    assert "\nclear()\n" not in clip
    assert "def init_scene(" in clip and "m.init_scene()" in pose


def test_all_anim_tools_import_without_scene_or_cli_side_effects():
    """所有 anim_*.py 顶层不得直接解析 CLI、打开/保存场景、写文件或执行渲染/导出。"""
    import ast
    forbidden = ("argv", "open_mainfile", "save_as_mainfile", "export_glb",
                 "write_json", "frame_set", "render.render", "bpy.ops",
                 "_load_scope", "load_scope", "init_scene", "clear(")
    bad = []
    for path in sorted((HERE / "anim").glob("anim_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef,
                                 ast.AsyncFunctionDef, ast.ClassDef, ast.If)):
                continue
            for call in (c for c in ast.walk(node) if isinstance(c, ast.Call)):
                name = ast.unparse(call.func)
                if any(k in name for k in forbidden):
                    bad.append((path.name, node.lineno, name))
    assert not bad, bad[:10]


def test_strip_timing_records_blend_and_influence_metadata():
    """Strip 混合/影响参数必须进入计划 timing；只差影响参数的两次引用也要标记 timing_differs。"""
    act = _Act("walk_ik", rng=(1, 25))

    def _mk(name, influence, animated):
        s = _Strip(act, name=name, frame_start=1, frame_end=25,
                   action_frame_start=1, action_frame_end=25)
        s.blend_type = "MULTIPLY"
        s.blend_in = 6.0
        s.blend_out = 4.0
        s.use_auto_blend = False
        s.influence = influence
        s.use_animated_influence = animated
        return s

    s1 = _mk("s1", 0.5, True)
    plan = build_action_plan(_Arm([_Track("track_a", [s1])]), [act])[0]
    t = plan["timing"]
    assert t["blend_type"] == "MULTIPLY"
    assert t["blend_in"] == 6.0 and t["blend_out"] == 4.0
    assert t["use_auto_blend"] is False
    assert t["influence"] == 0.5 and t["use_animated_influence"] is True
    # 默认采样域仍是可解析的 nla_scene：Animated Influence 只改权重，不改时间映射。
    assert plan_sampling_domain(plan) == SAMPLING_NLA_SCENE
    s2 = _mk("s2", 1.0, False)
    plan2 = build_action_plan(_Arm([_Track("ta", [s1]), _Track("tb", [s2])]), [act])[0]
    assert plan2["ambiguous"] is True and plan2["timing_differs"] is True


CASES = [("动作帧窗取整与步长", test_action_window_rounds_and_steps),
         ("NLA 多引用保留与歧义标记", test_build_action_plan_keeps_all_nla_refs_and_flags_ambiguity),
         ("NLA 多引用/时间偏移/Slot 归属", test_nla_multiref_same_action_timing_and_slot_ownership),
         ("NLA 实际时间映射采样域", test_plan_sampling_window_maps_nla_scene_and_preserves_action_local),
         ("NLA repeat 与 animated strip time", test_nla_repeat_and_animated_strip_time_domain),
         ("Strip 混合/影响参数进计划", test_strip_timing_records_blend_and_influence_metadata),
         ("采样迭代不偷改场景帧", test_iter_plan_frames_is_pure_and_callers_set_frame_explicitly),
         ("形变度量单源与压缩口径", test_measure_edge_deform_shared_metrics),
         ("三探针共用动作执行/度量层", test_three_probes_use_shared_action_and_metric_layer),
         ("clip_suite 入口守卫与标准导入", test_clip_suite_has_main_guard_and_pose_probe_imports_package),
         ("全部 anim_* 工具可安全 import", test_all_anim_tools_import_without_scene_or_cli_side_effects)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("动作层契约 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
