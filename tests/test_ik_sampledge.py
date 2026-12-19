"""test_ik_sampledge — IK 边长比读数的「短边排除」口径（2026-12-10 快照钉）

**为什么有它**：`tools/viewer/edge_metrics.py` 早就写过「袖口短边 4mm 拉 2mm 也是 50%，比例会骗人」，
但 `ik_accept` 的比例读数一直是**全量边**算的——1–3mm 的短边能把 max 放大成 6 倍
（实测 `matsuri_tripo_animated` L：p99 1.175 / max 7.328，比值 6.24）。
后来有人在 `ik_accept` 里加了一句 `keep = l0 >= 0.004`，但只过滤 p99、`stretch_max`
仍用全量，两列不是同一集合；阈值还是写死的 4mm（这批资产身高 1.0m/1.6m 混着，会漂）。

**本测试钉 `rigcheck_util.stretch_stats`**：
  1) p99 与 max 必须出自**同一集合**（不能一个过滤一个不过滤）；
  2) 阈值随尺度走：`max(4mm, 0.15×本侧中位边长)`，不是写死 4mm；
  3) 过滤后为空时回退全量，不静默 NaN；
  4) 被排除的短边要能报出条数与最大绝对增量（判「噪声还是真撕裂」的唯一依据）。
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from rigcheck_util import stretch_stats


class TestStretchStats(unittest.TestCase):
    def test_short_edge_spike_excluded_from_both(self):
        # 两条 1mm 短边被拉到 7 倍，两条 20mm 正常边 1.05 倍
        l0 = np.array([0.001, 0.001, 0.020, 0.020])
        l1 = np.array([0.007, 0.007, 0.021, 0.021])
        st = stretch_stats(l0, l1)
        self.assertLess(st["stretch_max"], 1.2, st)          # 尖峰来自短边，不该进 max
        self.assertLess(st["stretch_p99"], 1.2, st)
        self.assertEqual(st["edges_lt_thr"], 2, st)           # 两条被排除
        self.assertAlmostEqual(st["abs_max_lt_thr"], 6.0, places=1)  # 6mm 绝对增量仍报出来

    def test_max_and_p99_same_set(self):
        l0 = np.array([0.002, 0.020, 0.020, 0.030])
        l1 = np.array([0.012, 0.021, 0.030, 0.031])
        st = stretch_stats(l0, l1)
        # 若 max 用全量，会是 0.012/0.002 = 6.0；同集合后应来自 20/30mm 那几条
        self.assertLess(st["stretch_max"], 2.0, st)
        self.assertGreaterEqual(st["stretch_max"], st["stretch_p99"], st)

    def test_threshold_scales_with_mesh(self):
        # 1.6m 身高的件：中位边长 40mm → 阈值 6mm，不是 4mm
        l0 = np.full(10, 0.040)
        l1 = l0 * 1.0
        st = stretch_stats(l0, l1)
        self.assertAlmostEqual(st["short_edge_mm"], 6.0, places=1, msg=st)

    def test_all_short_falls_back_to_full(self):
        l0 = np.array([0.001, 0.001])
        l1 = np.array([0.002, 0.003])
        st = stretch_stats(l0, l1)
        self.assertFalse(np.isnan(st["stretch_p99"]), st)   # 回退全量，不静默 NaN
        self.assertEqual(st["edges_lt_thr"], 0, st)


if __name__ == "__main__":
    unittest.main(verbosity=2)
