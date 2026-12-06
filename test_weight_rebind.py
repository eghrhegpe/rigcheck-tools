# -*- coding: utf-8 -*-
"""test_weight_rebind.py — 件级骨白名单的判据钉住（docs/1003 §十一）

纯函数，不启 Blender。钉的是「哪根骨绝不该出现在哪个件上」：
崽雨那批离谱读数（弯右手小指 → 左腿 23.4 mm、抬右大臂 → 左腿 178.6 mm）
全部来自 heat 把手指/前臂焊在腿与臀上，白名单一旦漏掉一侧就会复现。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import weight_rebind as w  # noqa: E402

BONES = [
    "DEF-spine", "DEF-spine.001", "DEF-spine.002", "DEF-spine.003", "DEF-spine.004",
    "DEF-spine.005", "DEF-spine.006",
    "DEF-pelvis.L", "DEF-pelvis.R", "DEF-thigh.L", "DEF-thigh.R", "DEF-thigh.L.001",
    "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-toe.L.",
    "DEF-breast.L", "DEF-breast.R", "DEF-shoulder.L", "DEF-shoulder.R",
    "DEF-upper_arm.L", "DEF-forearm.L.001", "DEF-hand.L",
    "DEF-f_pinky.03.L", "DEF-f_pinky.03.R", "DEF-thumb.03.R",
    "DEF-hair_long_L_01_01", "DEF-hair_long_L_01_02", "DEF-hair_long_R_01_01",
]


def test_leg_has_no_hand_bones():
    """腿件不许有手指/前臂——这就是 178.6 mm 那条。（`DEF-toe.L.` 是测试里的坏名字，不该被吞）"""
    wl = w.zone_bones("leg_L_01", BONES)
    assert wl is not None
    assert not {b for b in wl if "pinky" in b or "forearm" in b or "thumb" in b}
    assert {"DEF-thigh.L", "DEF-shin.L"} <= wl


def test_leg_side_not_mixed():
    """左腿件不许拿右腿的骨（左右串味是多 agent 改白名单时最容易出的错）。"""
    wl = w.zone_bones("leg_R_02", BONES)
    assert "DEF-thigh.R" in wl and "DEF-thigh.L" not in wl


def test_head_has_no_breast_or_shoulder():
    """头壳挂 breast 0.26 / shoulder 0.73 是实测污染，白名单必须堵住。"""
    wl = w.zone_bones("head_01", BONES)
    assert "DEF-breast.L" not in wl and "DEF-shoulder.L" not in wl
    assert {"DEF-spine.005", "DEF-spine.006"} <= wl


def test_hair_only_own_chain():
    """长发件只留自己那条链 + spine.006；别的链骨不许混进来。"""
    wl = w.zone_bones("hair_long_L_01", BONES)
    assert wl == {"DEF-hair_long_L_01_01", "DEF-hair_long_L_01_02", "DEF-spine.006"}
    wl2 = w.zone_bones("hair_long_R_01", BONES)
    assert "DEF-hair_long_L_01_01" not in wl2


def test_mixed_piece_side_follows_dominant_bone():
    """`leg_L_01` 这种横跨两条腿的合壳：左右必须按**顶点主导骨**定，不许按件名一刀切。
    （按件名切会把右腿 1,147 个顶点强行吸到左大腿骨上。）"""
    wl = w.zone_bones("leg_L_01", BONES, "DEF-thigh.R")
    assert "DEF-thigh.R" in wl and "DEF-thigh.L" not in wl
    wl2 = w.zone_bones("leg_L_01", BONES, "DEF-thigh.L")
    assert "DEF-thigh.L" in wl2 and "DEF-thigh.R" not in wl2


def test_side_of():
    assert w.side_of("leg_L_01") == "L"
    assert w.side_of("arm_R_03") == "R"
    assert w.side_of("DEF-forearm.R.001") == "R"
    assert w.side_of("head_01") == "L"   # 无侧 → 默认 L，不影响无侧骨


def test_unknown_part_untouched():
    """认不出的件返回 None = 不动，宁可留污染也不许瞎改。"""
    assert w.zone_bones("mystery_01", BONES) is None


def test_far_ratio():
    wl = {"DEF-thigh.L"}
    assert w.far_ratio([("DEF-thigh.L", 0.6), ("DEF-f_pinky.03.R", 0.4)], wl) == 0.4
    assert w.far_ratio([("DEF-thigh.L", 1.0)], wl) == 0.0
    assert w.far_ratio([("x", 1.0)], None) == 0.0


def test_sum_stats():
    s = w.sum_stats([1.0, 1.0, 0.428, 0.95])
    assert s["min"] == 0.428
    assert s["lt_090"] == 25.0
    assert s["lt_099"] == 50.0


def main():
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"ok  {fn.__name__}")
    print(f"\nweight_rebind 判据 {len(fns)} 项全过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
