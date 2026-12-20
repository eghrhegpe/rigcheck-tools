# -*- coding: utf-8 -*-
"""test_geo_rig.py — 比例骨架的纯函数判据（不开 Blender）"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.rig import rig_geo as g  # noqa: E402

BOX = dict(z_min=0.0, z_max=1.0, x_min=-0.25, x_max=0.25, y_min=-0.15, y_max=0.15)


class LayoutTest(unittest.TestCase):
    def setUp(self):
        self.lay = g.rig_layout(**BOX, hand_z=0.52)
        self.bones = {b[0]: b for b in self.lay["bones"]}

    def test_bone_count(self):
        # 7 脊柱 + 左右各 (骨盆/大腿/小腿/脚/趾/胸/肩/上臂/前臂/手) = 27
        self.assertEqual(len(self.lay["bones"]), 27)

    def test_all_parents_exist(self):
        for n, _h, _t, p in self.lay["bones"]:
            if p:
                self.assertIn(p, self.bones, f"{n} 的父骨 {p} 不存在")

    def test_spine_chain_monotonic(self):
        names = ["DEF-spine"] + [f"DEF-spine.{i:03d}" for i in range(1, 7)]
        zs = [self.bones[n][1][2] for n in names]
        self.assertEqual(zs, sorted(zs))
        self.assertGreater(self.bones["DEF-spine.006"][2][2], 0.9)

    def test_side_symmetry(self):
        cx = self.lay["center"][0]
        for name, head, tail, _p in self.lay["bones"]:
            if name.endswith(".L"):
                rn = name[:-2] + ".R"
                self.assertIn(rn, self.bones)
                mirror = self.bones[rn]
                self.assertAlmostEqual(head[0] - cx, -(mirror[1][0] - cx), places=6)
                self.assertAlmostEqual(tail[0] - cx, -(mirror[2][0] - cx), places=6)

    def test_hand_uses_measured_z(self):
        self.assertAlmostEqual(self.bones["DEF-hand.L"][2][2], 0.52 - 0.02, places=6)
        self.assertAlmostEqual(self.bones["DEF-hand.L"][1][2], 0.52, places=6)

    def test_zero_height_raises(self):
        with self.assertRaises(ValueError):
            g.rig_layout(0.0, 0.0, -1.0, 1.0, -1.0, 1.0)


class HandLevelTest(unittest.TestCase):
    def _cloud(self):
        import numpy as np
        rng = np.random.default_rng(0)
        z = rng.uniform(-0.5, 0.5, 4000)
        x = rng.uniform(-0.1, 0.1, 4000)
        # 手臂段：z -0.1..0.3，|x| 0.25–0.33
        za = rng.uniform(-0.1, 0.3, 1200)
        xa = rng.choice([-1, 1], 1200) * rng.uniform(0.25, 0.33, 1200)
        return np.column_stack([np.concatenate([x, xa]), np.zeros(5200),
                                np.concatenate([z, za])])

    def test_finds_arm_bottom_not_skirt(self):
        z = g.hand_level(self._cloud())
        self.assertGreater(z, -0.16)
        self.assertLess(z, -0.02)

    def test_degenerate_falls_back(self):
        import numpy as np
        z = g.hand_level(np.zeros((0, 3)))
        self.assertTrue(np.isfinite(z))


class DeliveryFacingTest(unittest.TestCase):
    """geo_rig 朝向归一：四个正面轴转到交付朝向 +Y（`facing_spec_ok`），判不出返回 None。

    复现（2026-12-17 莲 Tripo 103 分件）：旧 `to_canonical` 只看横向宽轴、只会 +90°，
    面朝 +Y / −Y / −X 的件不转或转反 → 脚骨朝后、整个人背对交付朝向；且 103 分件时
    只量最大的一件当全身（height 0.3057 而非 0.9995）。
    """

    def test_four_fronts_to_plus_y(self):
        from tools.gate.axis_guard import rotate_xy
        for f in ((1.0, 0.0), (0.0, 1.0), (-1.0, 0.0), (0.0, -1.0)):
            deg = g.canon_deg_for_delivery(f)
            self.assertIsNotNone(deg)
            x, y = rotate_xy(f[0], f[1], deg)
            self.assertAlmostEqual(x, 0.0, places=6)
            self.assertAlmostEqual(y, 1.0, places=6)
        self.assertAlmostEqual(g.canon_deg_for_delivery("+X") % 360, 90.0)
        self.assertAlmostEqual(g.canon_deg_for_delivery("+Y") % 360, 0.0)

    def test_unknown_front_refused(self):
        self.assertIsNone(g.canon_deg_for_delivery("+Z"))
        self.assertIsNone(g.canon_deg_for_delivery(None))


if __name__ == "__main__":
    unittest.main()
