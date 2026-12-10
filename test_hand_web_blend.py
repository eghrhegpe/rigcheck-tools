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
import testkit  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
