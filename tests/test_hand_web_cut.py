# -*- coding: utf-8 -*-
"""hand_web_cut 纯函数单测：蹼面判定。"""
import os, sys
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from hand import hand_web_cut as hwc


def t_web_face():
    assert hwc.is_web_face(["DEF-f6", "DEF-f7", "DEF-f6"])
    assert hwc.is_web_face(["DEF-f3", None, "DEF-thumb"]), "一端无权重也算跨链"


def t_not_web():
    assert not hwc.is_web_face(["DEF-f6", "DEF-f6", "DEF-f6"])
    assert not hwc.is_web_face(["DEF-f6", None, None]), "单链+空权重不是蹼面"
    assert not hwc.is_web_face([None, None])


def t_parse_options_defaults_and_overrides():
    assert hwc._parse_options({}) == {"side": "R", "part": "", "fill": False,
                                      "curl": None, "save": "", "json": None}
    o = hwc._parse_options({"side": "L", "part": "arm_L", "fill": True,
                            "curl": "5,5,5", "save": "x.blend", "json": "r.json"})
    assert o["fill"] is True and o["side"] == "L" and o["curl"] == "5,5,5"
from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


def main():
    return testkit.sweep(globals())
if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
