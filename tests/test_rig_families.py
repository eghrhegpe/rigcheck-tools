# -*- coding: utf-8 -*-
"""rig_families：四套骨架规范的名字 → 解剖族。

为什么值得单测：这条规则被 `rig_anatomy`（Blender 内）和 `glb_gate`（纯 Python 出库闸门）
共用，历史漂过两次，每次都是"只改一侧"。而它只看名字，**名字写法的方言比逻辑本身更容易错**：

  · Mixamo 上臂叫 `Arm`、大腿叫 `UpLeg`（少一个 ers）、小腿叫 `Leg`
  · VRM/VRoid 大腿叫 `UpperLeg`（有 ers）—— 2026-12-13 实测落到 `endswith("leg")` 归成 calf，
    大腿整体进小腿族，CORE 硬判（整族 0 权重 = FAIL）随之全错
  · Rigify 带 `DEF-` 前缀，Tripo 带 `NeckTwist` 这类 twist 变体

所以这里不测"函数没崩"，测"**四套规范的规范名各自落在正确的族**"。
"""
import sys
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

from core.rig_families import family_of  # noqa: E402  （唯一实现已下沉 core；tools/rig/rig_families.py 是转发壳）

# (规范, 骨名, 期望族)
CASES = [
    # Mixamo
    ("mixamo", "Hips", "hip"), ("mixamo", "Spine", "spine"), ("mixamo", "Spine1", "spine"),
    ("mixamo", "Spine2", "spine"), ("mixamo", "Neck", "neck"), ("mixamo", "Head", "head"),
    ("mixamo", "LeftShoulder", "clavicle"), ("mixamo", "LeftArm", "upperarm"),
    ("mixamo", "LeftForeArm", "forearm"), ("mixamo", "LeftHand", "hand"),
    ("mixamo", "LeftUpLeg", "thigh"), ("mixamo", "LeftLeg", "calf"),
    ("mixamo", "LeftFoot", "foot"), ("mixamo", "LeftToeBase", "toe"),
    # Rigify
    ("rigify", "DEF-upper_arm.L", "upperarm"), ("rigify", "DEF-forearm.L", "forearm"),
    ("rigify", "DEF-hand.L", "hand"), ("rigify", "DEF-thigh.L", "thigh"),
    ("rigify", "DEF-shin.L", "calf"), ("rigify", "DEF-foot.L", "foot"),
    ("rigify", "DEF-toe.L", "toe"), ("rigify", "DEF-spine", "spine"),
    ("rigify", "DEF-spine.001", "spine"), ("rigify", "DEF-pelvis.L", "hip"),
    ("rigify", "DEF-shoulder.L", "clavicle"),
    # VRM / VRoid
    ("vrm", "J_Bip_C_Hips", "hip"), ("vrm", "J_Bip_C_Spine", "spine"),
    ("vrm", "J_Bip_C_Neck", "neck"), ("vrm", "J_Bip_C_Head", "head"),
    ("vrm", "J_Bip_L_UpperArm", "upperarm"), ("vrm", "J_Bip_L_LowerArm", "forearm"),
    ("vrm", "J_Bip_L_Hand", "hand"), ("vrm", "J_Bip_L_UpperLeg", "thigh"),
    ("vrm", "J_Bip_L_LowerLeg", "calf"), ("vrm", "J_Bip_L_Foot", "foot"),
    ("vrm", "J_Bip_L_ToeBase", "toe"),
    # Tripo / 实测坑
    ("tripo", "NeckTwist", "neck"), ("tripo", "Spine01", "spine"), ("tripo", "Arm", "upperarm"),
]


class RigFamilies(unittest.TestCase):
    def test_normative_names(self):
        bad = []
        for spec, name, want in CASES:
            got, _helper = family_of(name)
            if got != want:
                bad.append((spec, name, want, got))
        self.assertEqual(bad, [], f"{len(bad)}/{len(CASES)} 条规范名归错族：{bad}")

    def test_all_four_specs_covered(self):
        """每一套规范至少 3 条用例——防止只对着自家命名调参。"""
        from collections import Counter
        c = Counter(s for s, _, _ in CASES)
        for spec in ("mixamo", "rigify", "vrm", "tripo"):
            self.assertGreaterEqual(c[spec], 3, f"{spec} 覆盖不足：{c[spec]}")

    def test_upper_vs_lower_leg_boundary(self):
        """`UpperLeg` 不以 `upleg` 结尾（多一个 ers）—— 这是 2026-12-13 那个洞的根。

        这条同时断言"事实"和"结果"：事实没变（upperleg 确实不以 upleg 结尾），
        结果必须对。若哪天有人把 upperleg 分支删了，这里会红。
        """
        self.assertFalse("upperleg".endswith("upleg"))
        self.assertTrue("upperleg".endswith("leg"))
        self.assertEqual(family_of("J_Bip_L_UpperLeg")[0], "thigh")
        self.assertEqual(family_of("J_Bip_L_LowerLeg")[0], "calf")

    def test_suffix_and_prefix_normalized(self):
        """`Spine01` 与 `spine.006` 是同一把尺子；`DEF-`/`J_Bip_*` 前缀要剥。"""
        self.assertEqual(family_of("Spine01"), family_of("spine.006"))
        self.assertEqual(family_of("DEF-pelvis.L")[0], family_of("Hips")[0])

    def test_twist_is_helper(self):
        for n in ("NeckTwist", "upper_arm_tweak.L", "forearm_roll"):
            fam, helper = family_of(n)
            self.assertTrue(helper, f"{n} 应判为辅助/代偿骨")
            self.assertIsNotNone(fam)


if __name__ == "__main__":
    unittest.main()
