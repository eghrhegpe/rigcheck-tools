# -*- coding: utf-8 -*-
"""静态/动态缺陷差分纯逻辑测试（可复用于裙穿透/接缝/自交）。"""
from __future__ import annotations

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.defect_diff import diff_defects, summarize_history  # noqa: E402


def test_diff_classifies_persistent_introduced_resolved_and_worsened():
    base = {"a": 0.010, "b": 0.020, "c": 0.005}
    cur = {"a": 0.010, "b": 0.015, "d": 0.030}   # b 更近=加重；c 消失；d 新增
    r = diff_defects(base, cur, worsen_tol=0.002)
    assert r["baseline"] == 3 and r["animated"] == 3
    assert r["persistent_keys"] == {"a", "b"}
    assert r["introduced_keys"] == {"d"}
    assert r["resolved_keys"] == {"c"}
    assert r["worsened_keys"] == {"b"}
    assert (r["persistent"], r["introduced"], r["resolved"], r["worsened"]) == (2, 1, 1, 1)


def test_diff_small_change_not_worsened():
    r = diff_defects({"a": 0.010}, {"a": 0.0095}, worsen_tol=0.002)
    assert r["worsened"] == 0 and r["introduced"] == 0 and r["resolved"] == 0


def test_history_union_and_any_frame_worsened():
    base = {"old": 0.010, "worse": 0.020}
    frames = [
        {"old": 0.010, "worse": 0.020},
        {"old": 0.010, "worse": 0.012, "new": 0.030},
        {"old": 0.010},
    ]
    s = summarize_history(base, frames, worsen_tol=0.002)
    assert s == {"baseline": 2, "persistent": 2, "introduced": 1, "worsened": 1, "resolved": 0}


def test_history_resolved_when_absent_all_frames():
    base = {"gone": 0.010}
    s = summarize_history(base, [{}, {}], worsen_tol=0.002)
    assert s == {"baseline": 1, "persistent": 0, "introduced": 0, "worsened": 0, "resolved": 1}


CASES = [("单帧四类差分", test_diff_classifies_persistent_introduced_resolved_and_worsened),
         ("微小变化不算加重", test_diff_small_change_not_worsened),
         ("整段历史并集与加重", test_history_union_and_any_frame_worsened),
         ("整段消失项", test_history_resolved_when_absent_all_frames)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("缺陷差分 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
