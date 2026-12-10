# -*- coding: utf-8 -*-
"""hand_pose 纯函数单测：curl 参数解析（不需要 bpy）。"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import hand_pose as hp


def t_default():
    assert hp.parse_curl("") == [20.0, 20.0, 20.0]
    assert hp.parse_curl(None) == [20.0, 20.0, 20.0]


def t_three():
    assert hp.parse_curl("30,45,40") == [30.0, 45.0, 40.0]


def t_pad_and_trim():
    assert hp.parse_curl("10") == [10.0, 0.0, 0.0], "缺的段要补 0（不是补默认值）"
    assert hp.parse_curl("10,20,30,40") == [10.0, 20.0, 30.0], "多出来的段忽略"


def t_negative():
    assert hp.parse_curl("-12,-10,-8") == [-12.0, -10.0, -8.0], "负角＝过伸（张开）"
import testkit  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
