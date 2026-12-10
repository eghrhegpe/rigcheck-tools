# -*- coding: utf-8 -*-
"""weight_cross 纯函数单测：指骨识别 / 同链判定 / 三类分类 / 判词。"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import weight_cross as wc


def t_is_finger():
    assert wc.is_finger("DEF-f3.02.R")
    assert wc.is_finger("DEF-thumb.01.R")
    assert not wc.is_finger("DEF-forearm.R"), "前臂不算指骨"
    assert not wc.is_finger("DEF-f3.02.L"), "侧向要卡死"


def t_same_chain():
    assert wc.same_chain("DEF-f6.03.R", "DEF-f6.02.R")
    assert not wc.same_chain("DEF-f6.03.R", "DEF-f7.01.R")
    assert not wc.same_chain("DEF-f1.01.R", "DEF-thumb.01.R")


def t_classify():
    assert wc.classify("DEF-f6.03.R", "DEF-f6.03.R", 0.1, 0.0) == "ok"
    assert wc.classify("DEF-f6.03.R", "DEF-f6.02.R", 0.1, 0.0) == "same", "同链邻节不算串"
    assert wc.classify("DEF-f6.03.R", "DEF-f7.03.R", 0.030, 0.004) == "cross"
    assert wc.classify("DEF-f6.03.R", "DEF-f7.03.R", 0.004, 0.002, margin=0.003) == "ok", \
        "差距没超过 margin 不算串"
    assert wc.classify(None, "DEF-f7.03.R", 0.0, 0.0) == "none"


def t_verdict():
    assert wc.verdict(0, 0.40) == "PASS"
    assert wc.verdict(1, 0.40) == "FAIL"
    assert wc.verdict(0, 0.90) == "FAIL", "台阶超线即便零串也不放行"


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
