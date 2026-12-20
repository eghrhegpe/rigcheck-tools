# -*- coding: utf-8 -*-
"""hand_stub_common 纯函数单测：共享选项与最瘦指管选择（不需要 bpy）。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_stub_common as hsc  # noqa: E402


def t_parse_stub_options_defaults_and_overrides():
    assert hsc.parse_stub_options({}) == {"side": "R", "part": None, "expect": 5,
                                          "save": None, "json": None}
    o = hsc.parse_stub_options({"side": "l", "part": "arm_L", "expect": "4",
                                "save": "o.blend", "json": "r.json"})
    assert o == {"side": "L", "part": "arm_L", "expect": 4,
                 "save": "o.blend", "json": "r.json"}


def t_pick_stub_returns_none_when_within_expect():
    k, S = hsc.pick_stub([10, 12, 8], own=[0, 1, 2], hand=[0, 1, 2], expect=3)
    assert k is None and S == set()


def t_pick_stub_selects_slimmest_inside_hand_only():
    own = [0, 1, 1, 2, 1]
    hand = [0, 1, 2, 3]
    k, S = hsc.pick_stub([5, 1, 3], own, hand, expect=2)
    assert k == 1
    assert S == {1, 2}, "下标 4 不在 hand 内，不得选入"


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))