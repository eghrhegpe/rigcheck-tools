# -*- coding: utf-8 -*-
"""hand_web_blend 纯函数单测：边分类。"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import hand_web_blend as hw


def t_same():
    assert hw.classify_edge("DEF-f6", "DEF-f6") == "same"


def t_web():
    assert hw.classify_edge("DEF-f6", "DEF-f7") == "web", "不同指＝蹼边，是折叠主源"
    assert hw.classify_edge("DEF-f3", "DEF-thumb") == "web"


def t_palm():
    assert hw.classify_edge("DEF-f6", None) == "palm"
    assert hw.classify_edge(None, "DEF-f2") == "palm"


def t_other():
    assert hw.classify_edge(None, None) == "other"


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
