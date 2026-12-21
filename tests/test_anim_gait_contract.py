# -*- coding: utf-8 -*-
"""动画步态/探针契约测试：共享 IK 数学、walk/run 报告分离、旧探针委托。"""
from __future__ import annotations

import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from anim.anim_ik_math import (GAIT_DUAL_GROUND_TOL_M, GAIT_GROUND_TOL_M,  # noqa: E402
                               GAIT_KNEE_FORWARD_MIN_MM, GAIT_MAX_EDGE_RATIO,
                               GAIT_SKIRT_TORSO_MAX, GAIT_SLIDE_TOL_MM, GAIT_SPECS,
                               ankle_target, derive_pole, solve_knee,
                               evaluate_gait_verdict)


def _dist(a, b):
    return math.sqrt(sum((a[i] - b[i]) ** 2 for i in range(3)))


def test_two_bone_lengths_and_pole_side():
    hip, ankle = (0.0, 0.0, 1.0), (0.0, 0.0, 0.2)
    l1, l2 = 0.5, 0.5
    k_front = solve_knee(hip, ankle, l1, l2, (1.0, 0.0, 0.0))
    k_back = solve_knee(hip, ankle, l1, l2, (-1.0, 0.0, 0.0))
    assert k_front is not None and k_back is not None
    assert abs(_dist(hip, k_front) - l1) < 1e-6
    assert abs(_dist(k_front, ankle) - l2) < 1e-6
    assert k_front[0] > 0.0 and k_back[0] < 0.0
    # 超可达范围仍钳制出合法解（不返回 NaN），与旧解析解一致
    k_far = solve_knee(hip, (0.0, 0.0, 0.0), 0.5, 0.5, (1.0, 0.0, 0.0))
    assert k_far is not None
    assert all(math.isfinite(x) for x in k_far)
    assert solve_knee(hip, hip, l1, l2, (1.0, 0.0, 0.0)) is None


def test_derive_pole_projects_foot_direction_and_falls_back():
    p = derive_pole((0.0, 0.0, 1.0), (0.0, 0.0, 0.0), (0.0, 0.0, -1.0))
    # 脚骨与腿同向：退化回退 +X 投影
    assert abs(p[0] - 1.0) < 1e-6 and abs(p[2]) < 1e-6
    p2 = derive_pole((0.0, 0.0, 1.0), (0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    assert abs(p2[1] - 1.0) < 1e-6


def test_ankle_target_stance_swing_continuity():
    x0, z0, planted0 = ankle_target(0.0, 0.22, 0.6, 0.05, 0.10)
    assert abs(x0 - 0.11) < 1e-9 and abs(z0 - 0.10) < 1e-9 and planted0
    xm, zm, plantedm = ankle_target(0.6 - 1e-9, 0.22, 0.6, 0.05, 0.10)
    assert abs(xm + 0.11) < 1e-6 and abs(zm - 0.10) < 1e-9 and plantedm
    xs, zs, planteds = ankle_target(0.6, 0.22, 0.6, 0.05, 0.10)
    assert abs(xs + 0.11) < 1e-9 and abs(zs - 0.10) < 1e-9 and not planteds
    # 摆动中点抬到 lift，首尾回地
    xmid, zmid, _ = ankle_target(0.8, 0.22, 0.6, 0.05, 0.10)
    assert abs(xmid) < 1e-9 and abs(zmid - 0.15) < 1e-9
    xe, ze, _ = ankle_target(1.0 - 1e-9, 0.22, 0.6, 0.05, 0.10)
    assert abs(xe - 0.11) < 1e-6 and abs(ze - 0.10) < 1e-9


def test_gait_specs_report_names_separate():
    assert GAIT_SPECS["walk"]["report"] == "walk_ik.json"
    assert GAIT_SPECS["run"]["report"] == "run_ik.json"
    assert GAIT_SPECS["walk"]["read_tag"] != GAIT_SPECS["run"]["read_tag"]
    assert GAIT_SPECS["walk"]["action"] != GAIT_SPECS["run"]["action"]


def test_walk_run_are_thin_entrypoints_and_no_report_copy_bug():
    w = (HERE / "anim/anim_ik_walk.py").read_text(encoding="utf-8")
    r = (HERE / "anim/anim_ik_run.py").read_text(encoding="utf-8")
    gait = (HERE / "anim/anim_ik_gait.py").read_text(encoding="utf-8")
    for src, mode in ((w, "walk"), (r, "run")):
        assert f'run_gait("{mode}")' in src
        assert "def main(" not in src
    # run 报告不再写 walk_ik.json / WALK_READ
    assert 'spec["report"]' in gait
    assert 'spec["read_tag"]' in gait
    assert '"walk_ik.json"' not in gait
    assert 'WALK_READ' not in gait
    # 解析 IK 与 clip_suite 共用纯数学内核
    clip = (HERE / "core/anim_clip_suite.py").read_text(encoding="utf-8")
    assert "solve_knee" in clip and "derive_pole" in clip


def test_gait_verdict_rejects_injected_defects():
    """负控：滑步、反关节（膝盖负前向）、异常拉伸、脚底离地与裙摆异常都必须拒判。"""
    base = dict(sole_max_m=0.0001, sole_dual_max_m=0.002, slide_max_m=0.0006,
                skirt_log=[(0, 0, 0), (12, 0, 0)], base_pt=0,
                knee_forward_min_mm=-1.4, max_edge_ratio=1.08)
    ok, reasons = evaluate_gait_verdict("walk", **base)
    assert ok and reasons == [], reasons

    def rejected(mode="walk", **changes):
        args = dict(base)
        args.update(changes)
        good, why = evaluate_gait_verdict(mode, **args)
        assert not good and why, (mode, changes)
        return " ".join(why)

    assert "knee_forward_min_mm" in rejected(knee_forward_min_mm=-20.0)
    assert "slide_mm" in rejected(slide_max_m=0.003)
    assert "max_edge_ratio" in rejected(max_edge_ratio=1.85)
    assert "sole_max_mm" in rejected(sole_max_m=0.003)
    assert "sole_dual_mm" in rejected(sole_dual_max_m=0.020)
    assert "skirt_leg_max" in rejected(skirt_log=[(0, 2, 0), (12, 0, 0)])
    assert "skirt_torso_range" in rejected(skirt_log=[(0, 0, 3), (12, 0, 0)])
    ok_run, why_run = evaluate_gait_verdict(
        "run", sole_max_m=0.0001, sole_dual_max_m=0.0, slide_max_m=0.00022,
        skirt_log=[(0, 0, 0)], base_pt=0, knee_forward_min_mm=10.4, max_edge_ratio=1.082)
    assert ok_run and not why_run
    assert "skirt_torso_max" in rejected(
        "run", skirt_log=[(0, 0, 80)], max_edge_ratio=1.082, knee_forward_min_mm=10.0)


def test_gait_verdict_exact_thresholds_pass_and_just_over_reject():
    """边界：恰好压线必须通过（不可提前误报），刚越线必须拒判（不可漏报）。"""
    on = dict(sole_max_m=GAIT_GROUND_TOL_M, sole_dual_max_m=GAIT_DUAL_GROUND_TOL_M,
              slide_max_m=GAIT_SLIDE_TOL_MM / 1000.0,
              skirt_log=[(0, 0, GAIT_SKIRT_TORSO_MAX), (12, 0, GAIT_SKIRT_TORSO_MAX)],
              base_pt=GAIT_SKIRT_TORSO_MAX, knee_forward_min_mm=GAIT_KNEE_FORWARD_MIN_MM,
              max_edge_ratio=GAIT_MAX_EDGE_RATIO)
    ok, reasons = evaluate_gait_verdict("walk", **on)
    assert ok and reasons == [], reasons

    just_over = [
        ("sole_max_m", GAIT_GROUND_TOL_M + 1e-6, "sole_max_mm"),
        ("sole_dual_max_m", GAIT_DUAL_GROUND_TOL_M + 1e-6, "sole_dual_mm"),
        ("slide_max_m", (GAIT_SLIDE_TOL_MM + 0.01) / 1000.0, "slide_mm"),
        ("knee_forward_min_mm", GAIT_KNEE_FORWARD_MIN_MM - 0.01, "knee_forward_min_mm"),
        ("max_edge_ratio", GAIT_MAX_EDGE_RATIO + 1e-4, "max_edge_ratio"),
    ]
    for key, value, token in just_over:
        args = dict(on)
        args[key] = value
        good, why = evaluate_gait_verdict("walk", **args)
        assert not good and len(why) == 1 and token in why[0], (key, why)


def test_probe_nonla_delegates_to_standard_probe():
    src = (HERE / "anim/anim_probe_nonla.py").read_text(encoding="utf-8")
    assert "from anim_probe import main as probe_main" in src
    assert "rest_arrays" not in src and "edge_lengths" not in src


CASES = [("两骨长度与 pole 侧", test_two_bone_lengths_and_pole_side),
         ("pole 投影与退化回退", test_derive_pole_projects_foot_direction_and_falls_back),
         ("踝目标支撑/摆动连续", test_ankle_target_stance_swing_continuity),
         ("walk/run 参数与报告名分离", test_gait_specs_report_names_separate),
         ("入口薄壳与 run 报告修复", test_walk_run_are_thin_entrypoints_and_no_report_copy_bug),
         ("步态判据拒绝注入缺陷", test_gait_verdict_rejects_injected_defects),
         ("步态判据阈值压线通过/越线拒判", test_gait_verdict_exact_thresholds_pass_and_just_over_reject),
         ("旧探针委托标准实现", test_probe_nonla_delegates_to_standard_probe)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("动画契约 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
