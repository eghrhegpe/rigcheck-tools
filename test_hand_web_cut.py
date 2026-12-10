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
import testkit  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
