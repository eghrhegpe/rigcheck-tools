# -*- coding: utf-8 -*-
"""clav_yoke 纯函数测试（不需要 bpy）。python3 test_clav_yoke.py"""
import unittest

import numpy as np

from bind import bind_clav_yoke as cy


class Window(unittest.TestCase):
    def test_center_is_one(self):
        P = np.array([[0.0, 0.05, 0.80]])
        self.assertAlmostEqual(float(cy.yoke_window(P, 0.10, 0.26, 0.66, 0.74)[0]), 1.0)

    def test_outside_x_is_zero(self):
        P = np.array([[0.30, 0.05, 0.80]])
        self.assertAlmostEqual(float(cy.yoke_window(P, 0.10, 0.26, 0.66, 0.74)[0]), 0.0)

    def test_below_z_is_zero(self):
        P = np.array([[0.0, 0.05, 0.60]])
        self.assertAlmostEqual(float(cy.yoke_window(P, 0.10, 0.26, 0.66, 0.74)[0]), 0.0)

    def test_symmetric_in_x(self):
        P = np.array([[-0.12, 0.05, 0.72], [0.12, 0.05, 0.72]])
        f = cy.yoke_window(P, 0.10, 0.26, 0.66, 0.74)
        self.assertAlmostEqual(float(f[0]), float(f[1]))

    def test_no_cliff_across_window(self):
        # 1 cm 步长扫过窗口边界，相邻份额差必须很小（反例：z=0.70 切一刀 → 24.98×）
        zs = np.arange(0.60, 0.86, 0.01)
        P = np.stack([np.zeros_like(zs), np.full_like(zs, 0.05), zs], axis=1)
        f = cy.yoke_window(P, 0.10, 0.26, 0.66, 0.74)
        self.assertLess(float(np.abs(np.diff(f)).max()), 0.25)


class Retarget(unittest.TestCase):
    def _w(self, **kw):
        return dict(kw)

    def test_inside_shifts_share(self):
        P = np.array([[0.0, 0.05, 0.80]])
        w = [self._w(**{"DEF-upper_arm.L": 0.8, "DEF-spine.005": 0.2})]
        new, n = cy.retarget(w, P, 0.55, 0.10, 0.26, 0.66, 0.74)
        self.assertEqual(n, 1)
        self.assertAlmostEqual(new[0]["DEF-upper_arm.L"], 0.8 * 0.45)
        self.assertAlmostEqual(new[0]["DEF-shoulder.L"], 0.55)
        self.assertAlmostEqual(sum(new[0].values()), 1.0)

    def test_right_side_bone(self):
        P = np.array([[-0.05, 0.05, 0.80]])   # 中线上的 x=0 归 L（无关紧要），真右半边才走 R
        w = [self._w(**{"DEF-upper_arm.R": 1.0})]
        new, _ = cy.retarget(w, P, 0.55, 0.10, 0.26, 0.66, 0.74)
        self.assertNotIn("DEF-shoulder.L", new[0])

    def test_outside_untouched(self):
        P = np.array([[0.40, 0.05, 0.80]])
        w = [self._w(**{"DEF-upper_arm.L": 1.0})]
        new, n = cy.retarget(w, P, 0.55, 0.10, 0.26, 0.66, 0.74)
        self.assertEqual(n, 0)
        self.assertEqual(new[0], {"DEF-upper_arm.L": 1.0})

    def test_no_arm_weight_still_shifts(self):
        # 窗口内一律平移：跳过零手臂权的顶点会在窗口里留一条竖坎（实测 17.39×）
        P = np.array([[0.0, 0.05, 0.80]])
        w = [self._w(**{"DEF-spine.005": 1.0})]
        new, n = cy.retarget(w, P, 0.55, 0.10, 0.26, 0.66, 0.74)
        self.assertEqual(n, 1)
        self.assertAlmostEqual(new[0]["DEF-shoulder.L"], 0.55)
        self.assertAlmostEqual(new[0]["DEF-spine.005"], 0.45)


if __name__ == "__main__":
    unittest.main()
