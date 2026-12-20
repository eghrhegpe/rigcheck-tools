# -*- coding: utf-8 -*-
"""hand_web_blend 纯函数单测：边分类。"""
import os, sys
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from hand import hand_web_blend as hw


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


def t_parse_options_defaults_and_overrides():
    assert hw._parse_options({}) == {"side": "R", "part": "", "rounds": 6,
                                     "curl": None, "save": "", "json": None}
    o = hw._parse_options({"side": "L", "part": "arm_L", "rounds": "2",
                           "curl": "10,10,10", "save": "x.blend", "json": "r.json"})
    assert o == {"side": "L", "part": "arm_L", "rounds": 2,
                 "curl": "10,10,10", "save": "x.blend", "json": "r.json"}
from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
