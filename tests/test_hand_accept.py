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


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
