# -*- coding: utf-8 -*-
"""hand_dead_probe 纯函数单测：命名/环境/选控制骨/盒选点/位移分类/权重归因。"""
import os
import sys
from types import SimpleNamespace as NS

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from hand import hand_dead_probe as hd  # noqa: E402


def t_base_strips_one_prefix_and_suffix():
    assert hd.base("DEF-hand.L") == "hand"
    assert hd.base("ORG-f_index.01.R") == "f_index"
    assert hd.base("MCH-thumb.01.L") == "thumb"
    assert hd.base("手首.L") == "手首"
    assert hd.base("DEF-hand") == "hand"


def t_parse_env_defaults_and_override():
    assert hd.parse_env({}) == ("L", 0.06, 0.25)
    assert hd.parse_env({"SIDE": "R", "DISP": "30", "PAD": "0.5"}) == ("R", 0.03, 0.5)


def t_blend_path_accepts_delimiter_or_direct():
    assert hd.blend_path(["--", "/tmp/a.blend"]) == "/tmp/a.blend"
    assert hd.blend_path(["/tmp/a.blend"]) == "/tmp/a.blend"
    assert hd.blend_path(["--"]) is None
    assert hd.blend_path([]) is None


def t_choose_control_and_pick_def():
    names = {"hand_ik.L", "hand_fk.L", "DEF-hand.R"}
    assert hd.choose_control_name(names, "L") == "hand_fk.L", "候选顺序 hand_fk 优先"
    assert hd.choose_control_name(names, "R") is None
    bones = [NS(name="DEF-hand.L"), NS(name="ORG-hand.L"), NS(name="手首.L")]
    assert hd.pick_def_bone(bones) == "DEF-hand.L", "DEF 优先，其次短名"


def t_expanded_box_and_points_in_box():
    pts = np.array([[0.0, 0.0, 0.0], [1.0, 2.0, 4.0]])
    lo, hi = hd.expanded_box(pts, 0.25)
    assert np.allclose(lo, [-0.25, -0.5, -1.0])
    assert np.allclose(hi, [1.25, 2.5, 5.0])
    rest = np.array([[0.0, 0.0, 0.0], [2.0, 0.0, 0.0], [0.5, 1.0, 2.0]])
    assert hd.points_in_box(rest, lo, hi) == [0, 2]


def t_classify_displacement_thresholds():
    disp = np.array([0.5, 1.0, 2.01])
    moved, dead = hd.classify_displacement(disp, bone_delta=4.0)  # 阈值 2.0mm
    assert list(moved) == [False, False, True]
    assert list(dead) == [True, False, False]
    moved2, dead2 = hd.classify_displacement(np.array([0.6]), bone_delta=0.0)  # 阈值 0.5mm
    assert list(moved2) == [True] and list(dead2) == [True]


def t_weight_mass_and_top_weights():
    verts = [
        NS(groups=[NS(group=0, weight=2.0), NS(group=1, weight=1.0), NS(group=2, weight=0.0)]),
        NS(groups=[]),
        NS(groups=[NS(group=0, weight=3.0)]),
    ]
    mass, unweighted = hd.weight_mass(verts, [0, 1, 2], ["hand", "spine", "tail"])
    assert mass == {"hand": 5.0, "spine": 1.0}
    assert unweighted == 1
    assert hd.top_weights(mass, limit=1) == [("hand", 5.0)]


def t_hand_bones_of_filters_side_and_family():
    rig = NS(data=NS(bones=[NS(name=n) for n in (
        "DEF-hand.L", "DEF-hand.R", "DEF-f_index.01.L", "DEF-arm.L", "DEF-palm.R")]))
    assert [b.name for b in hd.hand_bones_of(rig, "L")] == ["DEF-hand.L", "DEF-f_index.01.L"]
    assert [b.name for b in hd.hand_bones_of(rig, "R")] == ["DEF-hand.R", "DEF-palm.R"]


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))