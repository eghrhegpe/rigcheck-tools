# -*- coding: utf-8 -*-
"""Experiment B/C：权重迁移补全与未见姿态回归 TDD。"""
import copy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from bind.bind_weight_repair import (inpaint_weights, select_trusted_matches, anchor_and_inpaint, filter_bones, select_weight_candidate_real,
                                smooth_local_weights, apply_local_weights,
                                transfer_with_inpaint,
                                select_non_regressing_candidate)  # noqa: E402


def test_inpaint_preserves_trusted_weights():
    # path 0-1-2-3: 0 固定 A，3 固定 B；中间应谐和插值
    weights = [{"A": 1.0}, {}, {}, {"B": 1.0}]
    trusted = [True, False, False, True]
    nb = [[1], [0, 2], [1, 3], [2]]
    out = inpaint_weights(weights, trusted, nb, iterations=500, tol=1e-9)
    assert out[0] == {"A": 1.0} and out[3] == {"B": 1.0}
    assert abs(out[1].get("A", 0) - 2.0 / 3.0) < 1e-6 and abs(out[1].get("B", 0) - 1.0 / 3.0) < 1e-6
    assert abs(out[2].get("A", 0) - 1.0 / 3.0) < 1e-6 and abs(out[2].get("B", 0) - 2.0 / 3.0) < 1e-6


def test_inpaint_nonnegative_normalized_and_isolated():
    weights = [{"A": 0.4, "B": 0.6}, {}, {}, {}]
    trusted = [True, False, False, False]
    nb = [[1], [0, 2], [1], []]     # 3 是断开顶点，无 trusted 源
    out = inpaint_weights(weights, trusted, nb, iterations=50)
    assert out[0] == {"A": 0.4, "B": 0.6}
    for i in (1, 2):
        assert all(v >= 0 for v in out[i].values())
        assert abs(sum(out[i].values()) - 1.0) < 1e-9
    assert out[3] == {}


def test_transfer_with_inpaint_trusted_selection():
    src = [{"A": 1.0}, {"B": 1.0}]
    matches = [0, 1, 0, None]
    conf = [0.9, 0.2, 0.8, 0.0]
    nb = [[1], [0, 2], [1, 3], [2]]
    out, trusted = transfer_with_inpaint(src, matches, nb, conf, threshold=0.5, iterations=200)
    assert trusted == [True, False, True, False]
    assert out[0] == {"A": 1.0} and out[2] == {"A": 1.0}
    assert abs(sum(out[1].values()) - 1.0) < 1e-9 and out[1].get("A", 0) > 0.5
    assert abs(sum(out[3].values()) - 1.0) < 1e-9 and out[3].get("A", 0) > 0.5


def test_weight_repair_preserves_other_parts():
    orig = [{"spine": 1.0}, {"arm": 1.0}, {"skirt": 1.0}, {"hair": 1.0}]
    region = [2]
    repl = [{"unused": 1.0}, {"unused2": 1.0}, {"thigh.L": 0.7, "spine": 0.3}, {"unused3": 1.0}]
    out = apply_local_weights(orig, region, repl)
    assert out[0] == orig[0] and out[1] == orig[1] and out[3] == orig[3]
    assert out[2] == {"thigh.L": 0.7, "spine": 0.3}
    # 局部平滑也只碰 region 内
    nb = [[1], [0, 2], [1, 3], [2]]
    sm = smooth_local_weights(orig, nb, region, iterations=1, factor=0.5)
    assert sm[0] == orig[0] and sm[1] == orig[1] and sm[3] == orig[3]


def test_weight_repair_unseen_pose_regression():
    baselines = {"walk": 2.5, "run": 2.0, "turn": 1.8}
    # walk 大幅改善但 run 退化超过 2%：必须拒绝
    overfit = {"name": "overfit_walk", "metrics": {"walk": 1.0, "run": 3.0, "turn": 1.7}}
    safe = {"name": "safe", "metrics": {"walk": 2.0, "run": 1.95, "turn": 1.75}}
    best, report = select_non_regressing_candidate([overfit, safe], baselines, tol=0.02)
    assert best is not None and best["name"] == "safe"
    assert any(r["name"] == "overfit_walk" and not r["ok"] for r in report)
    assert any("regressed:run" in reason for r in report for reason in r["reasons"])
    none_best, _ = select_non_regressing_candidate([overfit], baselines, tol=0.02)
    assert none_best is None


def test_anchor_and_inpaint_preserves_outside_and_anchors():
    orig = [{"A": 1.0}, {"X": 1.0}, {"C": 1.0}, {"D": 1.0}]
    nb = [[1], [0, 2], [1, 3], [2]]
    region = [1, 2]
    anchors = {2: {"B": 1.0}}
    out, trusted = anchor_and_inpaint(orig, nb, region, anchors, iterations=200)
    assert trusted == [True, False, True, True]
    assert out[0] == orig[0] and out[3] == orig[3]
    assert out[2] == {"B": 1.0}
    # vertex1 在 A(1) 与 B(1) 之间：谐和权重 0.5/0.5
    assert abs(out[1].get("A", 0) - 0.5) < 1e-6 and abs(out[1].get("B", 0) - 0.5) < 1e-6
    assert abs(sum(out[1].values()) - 1.0) < 1e-9


def test_filter_bones_keeps_only_family():
    w = {"DEF-hips": 0.4, "DEF-thigh.L": 0.5, "DEF-arm.L": 0.1}
    out = filter_bones(w, ["DEF-hips", "DEF-thigh.L"])
    assert set(out) == {"DEF-hips", "DEF-thigh.L"}
    assert abs(out["DEF-hips"] - 0.4 / 0.9) < 1e-9
    assert filter_bones({"arm": 1.0}, ["hips"]) == {}


def test_select_weight_candidate_real_multipose_constraints():
    base = {"clips": {
        "walk": {"gate_p99": 2.5, "exceedance_ratio": 0.01,
                 "meshes": {"skirt": {"p99": 2.5, "smax": 4.0}, "leg": {"p99": 1.5, "smax": 3.0}}},
        "run": {"gate_p99": 3.0, "exceedance_ratio": 0.02,
                "meshes": {"skirt": {"p99": 3.0, "smax": 5.0}, "leg": {"p99": 1.6, "smax": 3.1}}},
        "turn": {"p99_worst_mesh": 2.4, "exceedance_ratio": 0.006,
                 "meshes": {"skirt": {"p99": 2.4, "smax": 3.5}, "leg": {"p99": 1.4, "smax": 2.9}}}}}
    good = {"clips": {
        "walk": {"gate_p99": 2.0, "exceedance_ratio": 0.008,
                 "meshes": {"skirt": {"p99": 2.0, "smax": 3.8}, "leg": {"p99": 1.5, "smax": 3.0}}},
        "run": {"gate_p99": 2.95, "exceedance_ratio": 0.02,
                "meshes": {"skirt": {"p99": 2.95, "smax": 5.0}, "leg": {"p99": 1.6, "smax": 3.1}}},
        "turn": {"p99_worst_mesh": 2.35, "exceedance_ratio": 0.006,
                 "meshes": {"skirt": {"p99": 2.35, "smax": 3.5}, "leg": {"p99": 1.4, "smax": 2.9}}}}}
    overfit = {"clips": {
        "walk": {"gate_p99": 1.7, "exceedance_ratio": 0.002,
                 "meshes": {"skirt": {"p99": 1.7, "smax": 3.0}, "leg": {"p99": 1.5, "smax": 3.0}}},
        "run": {"gate_p99": 3.3, "exceedance_ratio": 0.025,
                "meshes": {"skirt": {"p99": 3.3, "smax": 6.0}, "leg": {"p99": 1.6, "smax": 3.1}}},
        "turn": {"p99_worst_mesh": 2.3, "exceedance_ratio": 0.006,
                 "meshes": {"skirt": {"p99": 2.3, "smax": 3.5}, "leg": {"p99": 1.4, "smax": 2.9}}}}}
    bad_other = {"clips": {
        "walk": {"gate_p99": 2.0, "exceedance_ratio": 0.008,
                 "meshes": {"skirt": {"p99": 2.0, "smax": 3.8}, "leg": {"p99": 1.7, "smax": 3.0}}},
        "run": good["clips"]["run"], "turn": good["clips"]["turn"]}}
    reps = [{"candidate": "W1", "changed_vertices": 10, "outside_region_changed": 0},
            {"candidate": "W2", "changed_vertices": 10, "outside_region_changed": 0},
            {"candidate": "W3", "changed_vertices": 10, "outside_region_changed": 0}]
    out = select_weight_candidate_real(base, {"W1": good, "W2": overfit, "W3": bad_other}, reps,
                                       target_clip="walk", mesh="skirt")
    assert out["selected"] == "W1" and out["preserve_original"] is False
    by = {r["name"]: r for r in out["candidates"]}
    assert any("holdout_regressed:run" in x for x in by["W2"]["reasons"])
    assert any("non_target_mesh_changed" in x for x in by["W3"]["reasons"])
    none = select_weight_candidate_real(base, {"W2": overfit}, [reps[1]],
                                        target_clip="walk", mesh="skirt")
    assert none["selected"] is None and none["preserve_original"] is True


CASES = [("inpaint 保留可信权重", test_inpaint_preserves_trusted_weights),
         ("inpaint 非负归一与孤立分量", test_inpaint_nonnegative_normalized_and_isolated),
         ("高置信度迁移 + 低置信度补全", test_transfer_with_inpaint_trusted_selection),
         ("局部修复不碰其他部件", test_weight_repair_preserves_other_parts),
         ("未见姿态回归淘汰过拟合候选", test_weight_repair_unseen_pose_regression),
         ("锚点+补全保留边界与锚点", test_anchor_and_inpaint_preserves_outside_and_anchors),
         ("骨族过滤只保留允许骨", test_filter_bones_keeps_only_family),
         ("真实多姿态非回归选择保留原始", test_select_weight_candidate_real_multipose_constraints)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("权重修复 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
