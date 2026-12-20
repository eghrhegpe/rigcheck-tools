# -*- coding: utf-8 -*-
"""arm_torso_rules 纯函数单测：臂/躯干骨分类、骨对归并、环/条形状判据。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from core.arm import torso_rules as tr


def t_classify_bone_arm_tokens():
    for name in ("DEF-shoulder.L", "DEF-upper_arm.L", "DEF-forearm.R", "DEF-hand.L",
                 "DEF-palm.L", "DEF-f_index.01.L", "DEF-thumb.02.R"):
        assert tr.classify_bone(name) == "arm", name


def t_classify_bone_torso_tokens():
    for name in ("DEF-chest", "DEF-spine.005", "DEF-pelvis", "DEF-breast.L",
                 "DEF-torso", "DEF-hips"):
        assert tr.classify_bone(name) == "torso", name


def t_classify_bone_unknown_and_priority():
    assert tr.classify_bone("DEF-head") is None
    assert tr.classify_bone("DEF-thigh.L") is None
    # 先判 arm 再判 torso：名字同时含两类 token 时归 arm（与旧 cls 一致）
    assert tr.classify_bone("DEF-upper_arm_chest") == "arm"


def t_pair_key_is_order_independent():
    assert tr.pair_key("DEF-upper_arm.L", "DEF-chest") == tr.pair_key("DEF-chest", "DEF-upper_arm.L")
    assert tr.pair_key("a", "b") == "a|b"


def t_side_of_pair():
    assert tr.side_of_pair("DEF-upper_arm.L", "DEF-chest") == "L"
    assert tr.side_of_pair("DEF-upper_arm.R", "DEF-chest") == "R"
    assert tr.side_of_pair("DEF-upper_arm.L", "DEF-upper_arm.R") == "L", "L 优先，与旧口径一致"
    assert tr.side_of_pair("DEF-spine", "DEF-chest") == "?"


def t_edge_shape_threshold_is_strict():
    # 环长（横向 max(x,y)）/ 厚度 z > 3 判 ring，否则 strip
    assert tr.edge_shape(0.31, 0.05, 0.10) == "ring"
    assert tr.edge_shape(0.05, 0.31, 0.10) == "ring"
    assert tr.edge_shape(0.30, 0.05, 0.10) == "strip", "比值恰为 3.0 不算 ring"
    assert tr.edge_shape(0.3001, 0.0, 0.10) == "ring"
    assert tr.edge_shape(0.01, 0.01, 0.0) == "ring", "z 跨度为 0 时按 1e-6 保护"


def t_z_band_scales_by_height():
    lo, hi = tr.z_band(0.5, 1.2, 0.78, 0.88)
    assert abs(lo - (0.5 + 0.78 * 1.2)) < 1e-9
    assert abs(hi - (0.5 + 0.88 * 1.2)) < 1e-9


def t_scripts_use_shared_core():
    root = HERE
    with open(os.path.join(root, "tools/rig/rig_arm_torso_probe.py"), encoding="utf-8") as _fh:
        src = _fh.read()
    assert "from core.arm import torso_rules as TR" in src
    assert "def cls(" not in src, "骨分类已收归 arm.torso_rules"
    for needle in ("TR.classify_bone(", "TR.pair_key(", "TR.side_of_pair(",
                   "TR.z_band(", "TR.edge_shape("):
        assert needle in src, needle


from infrastructure.ci import testkit  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main():
    return testkit.sweep(globals())


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))