# -*- coding: utf-8 -*-
"""test_weight_diff.py — 四同对照的参数解析与拓扑判定（纯 Python，不开 Blender）

踩过的坑：`--degs -70,70` 会被 argparse 当成两个位置参数，必须写成 `--degs=-70,70`；
解析器要同时吃「空格分参数」和「逗号/冒号列表」两种写法，否则测试第一格姿势就丢。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.weight import weight_diff as wd
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def case_parse_space():
    o = wd._parse(["--other", "b.blend", "--bones", "DEF-spine.002,DEF-upper_arm.L",
                   "--json", "d.json"])
    return (o.get("other") == "b.blend"
            and o.get("bones") == "DEF-spine.002,DEF-upper_arm.L"
            and o.get("json") == "d.json")


def case_parse_flag_only():
    o = wd._parse(["--verbose", "--other", "b.blend"])
    return o.get("verbose") is True and o.get("other") == "b.blend"


def case_range_list():
    return wd._range("-70,70,-60,60", [0]) == [-70, 70, -60, 60]


def case_range_step():
    return wd._range("-60:60:30", [0]) == [-60, -30, 0, 30, 60]


def case_range_default():
    return wd._range("", [-70, 70]) == [-70, 70]


def case_range_float_token():
    # Blender 传进来的角度可能带 .0
    return wd._range("-70.0,70.0", [0]) == [-70, 70]


CASES = [("空格分参数", case_parse_space),
         ("纯开关", case_parse_flag_only),
         ("逗号列表", case_range_list),
         ("冒号步进", case_range_step),
         ("缺省回退", case_range_default),
         ("小数角度", case_range_float_token)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        ok = fn()
        print(("  OK " if ok else "  FAIL ") + name)
        bad += 0 if ok else 1
    print("weight_diff 参数解析 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    raise SystemExit(emit_rc(1 if bad else 0))
