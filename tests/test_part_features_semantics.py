# -*- coding: utf-8 -*-
"""part_features 的语义量回归：尺度不变、H=0 不崩、侧别不被顶点密度带偏。

背景（2026-12-12）：`crosses_mid` 原来用绝对 0.01 判"跨中线"，同一件东西
1:100 缩放后结论相反；而 `part_roles` 正是靠 crosses_mid 决定要不要强制归一为 L，
所以它错了会把躯干按质心分到单侧。`side` 原来用顶点均值，单侧件顶点挤在内侧时会反侧。
"""
import os
import sys
import unittest

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path[:0] = [_ROOT, os.path.join(_ROOT, "part"), os.path.join(_HERE, "fixtures")]

import part_features_probe as P  # noqa: E402  （导入时会 stub 掉 bpy）


class PartFeaturesSemantics(unittest.TestCase):
    def test_matrix_no_red(self):
        reds = [r for r in P.run() if P.verdict(r).startswith("红")]
        self.assertEqual(reds, [], f"{len(reds)} 条红")

    def test_crosses_mid_is_scale_invariant(self):
        """同一件躯干在 0.001 / 1 / 100 三种尺度下，crosses_mid 必须一致为 True。"""
        got = []
        for s in (0.001, 1.0, 100.0):
            pts = P._box(0, 0, 0, 0.4 * s, 0.2 * s, 0.6 * s)
            f = P._run_one(f"t@{s}", pts, None, 1.7)
            got.append((s, f["crosses_mid"]))
        self.assertEqual([g[1] for g in got], [True, True, True], f"尺度改变了结论：{got}")

    def test_side_uses_bbox_not_density(self):
        """左件即使 95% 顶点挤在中线内侧，侧别也不能翻。"""
        rng = np.random.default_rng(7)
        dense = rng.uniform([0.001, -0.05, -0.5], [0.02, 0.05, 0.5], size=(950, 3))
        sparse = rng.uniform([0.10, -0.05, -0.2], [0.14, 0.05, 0.2], size=(50, 3))
        pts = np.vstack([dense, sparse])
        f = P._run_one("left_dense", pts, None, 1.7)
        self.assertEqual(f["side"], "L")

    def test_zero_height_does_not_crash(self):
        pts = P._box(0, 0, 0, 0.2, 0.2, 0.2)
        f = P._run_one("h0", pts, None, 0.0)
        self.assertEqual(f["zspan"], 0.0)
        self.assertEqual(f["xspan"], 0.0)

    def test_degenerate_inputs(self):
        for name, pts in (("dot", np.array([[0.02, 0.0, 1.0]])),
                          ("collapsed", np.zeros((30, 3)))):
            f = P._run_one(name, pts, None, 1.7)
            self.assertIsNotNone(f, f"{name} 不该返回 None")
            self.assertFalse(f["crosses_mid"], f"{name} 不该判为跨中线")


if __name__ == "__main__":
    unittest.main(verbosity=2)
