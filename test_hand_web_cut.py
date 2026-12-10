# -*- coding: utf-8 -*-
"""hand_web_cut 纯函数单测：蹼面判定。"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import hand_web_cut as hwc


def t_web_face():
    assert hwc.is_web_face(["DEF-f6", "DEF-f7", "DEF-f6"])
    assert hwc.is_web_face(["DEF-f3", None, "DEF-thumb"]), "一端无权重也算跨链"


def t_not_web():
    assert not hwc.is_web_face(["DEF-f6", "DEF-f6", "DEF-f6"])
    assert not hwc.is_web_face(["DEF-f6", None, None]), "单链+空权重不是蹼面"
    assert not hwc.is_web_face([None, None])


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
