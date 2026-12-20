# -*- coding: utf-8 -*-
"""hand_follow 纯函数单测：跟随率与判词（不需要 bpy）。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_follow as hf  # noqa: E402


def t_ratio_zero_drive():
    assert hf.ratio(0.01, 0.0001) == 0.0, "分母 <0.2mm 视为未驱动"


def t_ratio_normal_and_clamp():
    assert abs(hf.ratio(0.05, 0.10) - 0.5) < 1e-9
    assert hf.ratio(0.20, 0.10) == 1.0, "跟随率封顶 1"
    assert hf.ratio(-0.10, 0.10) == 0.0, "负值夹到 0"


def t_verdict_fail_when_dead_and_weak():
    assert hf.verdict(0.10, 0.20, 0.0) == "FAIL"


def t_verdict_warn_when_self_moves():
    assert hf.verdict(0.10, 0.20, 1.0).startswith("WARN")


def t_verdict_ok():
    assert hf.verdict(0.30, 0.10, 0.0).startswith("OK")
    assert hf.verdict(0.10, 0.30, 0.0).startswith("OK")


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))