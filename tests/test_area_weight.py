"""面积加权分位数（p99_w）的单元测试。

动机（2026-12-06）：按边计数的 p99 把 54,050 条边等权，碎拓扑（蕾丝/发丝/裙边）
天然边多、会把尾部抬起来。改成"每条边代表多少面积"再取分位，p99 的含义才变成
"多大比例的表面被拉过头"。这里锁住三件事：等权时贴近 numpy、面积倾斜时不被碎边带跑、
空样本/形状不符不抛。
"""
import unittest

import numpy as np

from rigcheck_util import weighted_quantile


class TestWeightedQuantile(unittest.TestCase):
    def test_uniform_matches_numpy(self):
        v = np.arange(100, dtype=float)
        w = np.ones(100)
        self.assertAlmostEqual(weighted_quantile(v, w, 0.99), 98.0, delta=1.0)
        self.assertAlmostEqual(weighted_quantile(v, w, 0.5), 49.0, delta=1.0)

    def test_small_area_spikes_do_not_dominate(self):
        # 1000 条 1mm² 的碎边拉了 40mm（占总面积 0.1%），大面 99.9% 面积只动 1mm
        v = np.array([40.0] * 1000 + [1.0])
        w = np.array([1.0] * 1000 + [1_000_000.0])
        self.assertGreater(np.quantile(v, 0.99), 30.0)   # 按边计数：报 40mm
        self.assertLess(weighted_quantile(v, w, 0.99), 2.0)  # 按面积：报 1mm

    def test_zero_weights_ignored(self):
        v = np.array([5.0, 99.0, 6.0])
        w = np.array([1.0, 0.0, 1.0])
        self.assertAlmostEqual(weighted_quantile(v, w, 0.99), 6.0)

    def test_empty_and_mismatch_return_zero(self):
        self.assertEqual(weighted_quantile([], [], 0.99), 0.0)
        self.assertEqual(weighted_quantile([1.0, 2.0], [1.0], 0.99), 0.0)
        self.assertEqual(weighted_quantile([1.0, 2.0], [0.0, 0.0], 0.99), 0.0)


if __name__ == "__main__":
    unittest.main()
