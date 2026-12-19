# -*- coding: utf-8 -*-
"""testkit 的三个断言助手：eq / cond / count。

为什么单独测：它们是「新测试该用的那份」，一旦自己的语义漂了，
所有新写的测试都会跟着漂，而且漂得很安静（把失败记成通过是不会有报错的）。
"""
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.ci import testkit as tk

FAILS = []


def test_eq_equal_is_silent():
    f = []
    tk.eq("相同值", 1, 1, f)
    assert f == [], f


def test_eq_mismatch_records_one_line():
    f = []
    tk.eq("不同值", 1, 2, f)
    assert len(f) == 1 and "got 1, want 2" in f[0], f


def test_eq_without_sink_raises():
    """不传 fails 时必须是抛，不能静默——静默等于这条判据从来没跑过。"""
    try:
        tk.eq("无接收方", 1, 9)
    except AssertionError as e:
        assert "got 1, want 9" in str(e), e
    else:
        raise AssertionError("应当抛 AssertionError")


def test_cond_true_is_silent():
    f = []
    assert tk.cond("成立", True, "", f) is True
    assert f == [], f


def test_cond_false_carries_detail():
    f = []
    assert tk.cond("不成立", False, "缺 pose_sidecar", f) is False
    assert len(f) == 1 and "缺 pose_sidecar" in f[0], f


def test_count_tallies_both_sides():
    t = {}
    tk.count("a", True, t)
    tk.count("b", False, t)
    tk.count("c", True, t)
    assert t == {"pass": 2, "fail": 1}, t


def test_count_does_not_leak_between_tallies():
    a, b = {}, {}
    tk.count("a", True, a)
    assert b == {}, b


CASES = [("相等不记", test_eq_equal_is_silent),
         ("不等记一条", test_eq_mismatch_records_one_line),
         ("无接收方则抛", test_eq_without_sink_raises),
         ("cond 真不记", test_cond_true_is_silent),
         ("cond 假带详情", test_cond_false_carries_detail),
         ("count 两边都数", test_count_tallies_both_sides),
         ("count 计数表不串", test_count_does_not_leak_between_tallies)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("testkit 断言助手 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
