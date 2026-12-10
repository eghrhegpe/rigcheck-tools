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


def main():
    names = [k for k, v in sorted(globals().items()) if k.startswith("t_") and callable(v)]
    fails = 0
    for n in names:
        try:
            globals()[n](); print("PASS " + n)
        except AssertionError as e:
            fails += 1; print("FAIL " + n + " -> " + repr(e))
    print("%d/%d PASS" % (len(names) - fails, len(names)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
