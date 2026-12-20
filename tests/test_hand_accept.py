# -*- coding: utf-8 -*-
"""hand_accept 纯函数单测：总判语义 + 覆盖小样本过滤。"""
import os, sys
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from hand import hand_accept as ha


def t_overall_fail_wins():
    assert ha.overall([{"state": "WARN"}, {"state": "FAIL"}]) == "FAIL"


def t_overall_warn():
    assert ha.overall([{"state": "PASS"}, {"state": "WARN"}]) == "PASS-WARN"


def t_overall_skip_only():
    assert ha.overall([{"state": "SKIP"}, {"state": "PASS"}]) == "PASS"


def t_min_cover_drops_small_region():
    cov = {"DEF-f1.02.L": {"region": 40, "cover": 0.92},
           "DEF-f2.03.L": {"region": 11, "cover": 0.50}}
    v, n = ha.min_cover(cov)
    assert abs(v - 0.92) < 1e-9 and n == 1.0, "11 点的小区不该判红"


def t_min_cover_skips_proximal_seg():
    # 指根（.01）天然由掌骨主导：把它算进覆盖会稳定误红（v3 L 实测 f1.01 0.379）
    cov = {"DEF-f1.01.L": {"region": 29, "cover": 0.379},
           "DEF-f5.02.L": {"region": 46, "cover": 0.522}}
    v, n = ha.min_cover(cov)
    assert abs(v - 0.522) < 1e-9 and n == 1.0, ".01 应退出覆盖判定"


def t_min_cover_empty():
    assert ha.min_cover({}) == (0.0, 0.0)


def t_has_finger_bones_per_side():
    from types import SimpleNamespace
    arm = SimpleNamespace(data=SimpleNamespace(bones=[
        SimpleNamespace(name="DEF-f1.01.L"),
        SimpleNamespace(name="DEF-hand.L"),
    ]))
    assert ha.has_finger_bones(arm, "L") is True
    assert ha.has_finger_bones(arm, "R") is False


def t_parse_options_and_whole_body():
    o = ha._parse_options({})
    assert o["sides"] == ["L", "R"] and o["merge"] == 0.018
    assert o["judge_segs"] == (".02", ".03") and o["region_mm"] == 35.0
    assert ha._parse_options({"side": "R", "judge-segs": ".03"})["sides"] == ["R"]
    assert ha._is_whole_body("", "body") is True
    assert ha._is_whole_body("", "arm_R") is False
    assert ha._is_whole_body("arm_R", "body") is False


def t_finger_rows_contract():
    c = {"digits": 5, "tip_candidates": 7, "web": {"max_ratio": 0.5}}
    rows = ha._finger_rows(c, 5, 0.018, 0.85)
    assert [r["row"] for r in rows] == ["finger_count", "web"]
    assert all(r["state"] == "PASS" for r in rows)
    bad = ha._finger_rows({"digits": 4, "tip_candidates": 4,
                           "web": {"max_ratio": 0.9}}, 5, 0.018, 0.85)
    assert [r["state"] for r in bad] == ["FAIL", "FAIL"]


def t_cross_coverage_pose_rows_contract():
    assert [r["state"] for r in ha._cross_coverage_rows({}, 20, (".02",), 35.0)] == ["SKIP", "SKIP"]
    wj = {"n_cross": 0, "pairs": [], "coverage": {"DEF-f1.02.L": {"region": 30, "cover": 0.9}}}
    rows = ha._cross_coverage_rows(wj, 20, (".02",), 35.0)
    assert [r["state"] for r in rows] == ["PASS", "PASS"]
    assert rows[1]["val"] == 0.9
    assert ha._pose_rows({}, 1.3, "20,20,20")[0]["state"] == "SKIP"
    assert ha._pose_rows({"p95": 1.1, "self_int": 0}, 1.3, "20,20,20")[0]["state"] == "PASS"
    assert ha._pose_rows({"p95": 1.1, "self_int": 2}, 1.3, "20,20,20")[0]["state"] == "WARN"
    assert ha._pose_rows({"p95": 1.4, "self_int": 0}, 1.3, "20,20,20")[0]["state"] == "FAIL"
    assert len(ha._skip_side_block()["rows"]) == len(ha.ROWS)


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
