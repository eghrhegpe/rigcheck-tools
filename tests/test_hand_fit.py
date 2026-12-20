# -*- coding: utf-8 -*-
"""hand_fit 纯函数单测：手组选择/阈值计数/权重读取/无 bpy 可导入。"""
import os
import sys
from types import SimpleNamespace as NS

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_fit as hf  # noqa: E402


def t_pick_hand_group_prefers_def_then_hand():
    assert hf.pick_hand_group({"DEF-hand.L", "hand.L"}, {"DEF-hand.L", "hand.L"}, "L") == "DEF-hand.L"
    assert hf.pick_hand_group({"hand.L"}, {"hand.L"}, "L") == "hand.L"
    assert hf.pick_hand_group({"DEF-hand.L"}, {"hand.L"}, "L") is None
    assert hf.pick_hand_group({"DEF-hand.R"}, {"DEF-hand.R"}, "L") is None


def t_count_weight_thresholds_strict_inequalities():
    assert hf.count_weight_thresholds([0.0, 0.2, 0.2001, 0.5, 0.5001, 1.0]) == (2, 4)
    assert hf.count_weight_thresholds([]) == (0, 0)


def t_side_weights_reads_matching_group_or_zero():
    ob = NS(data=NS(vertices=[
        NS(groups=[NS(group=0, weight=1.0), NS(group=1, weight=0.3)]),
        NS(groups=[NS(group=1, weight=0.4)]),
        NS(groups=[]),
    ]))
    ws = hf.side_weights(ob, 1)
    assert [w for w, _v in ws] == [0.3, 0.4, 0.0]


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))