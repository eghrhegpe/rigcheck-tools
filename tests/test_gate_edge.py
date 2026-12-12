# -*- coding: utf-8 -*-
"""test_gate_edge.py — 闸门判据的边界回归网（2026-12-10 三十六轮末，纯 stdlib，不开 Blender）。

盯的是「判词不是从证据里长出来的」这一族。四条都是**静默放行**，不是崩：

1. `pose_sweep.verdict` 的尖刺判据只在「按 p99.9 选出的那一行」上查 → 某个件 p99.9 不高
   但尖刺 2%，只要同类别里有别的件 p99.9 更高，尖刺就永远不被看见。G6t 明明写着
   "尖刺占比≤0.50%"，实际只查了一行。
2. `bind_gate._by_part` 同病：只按 p99.9 挑行，落选行的 spike_rate 直接丢。
3. `rigid_part_verdict` 文档写「口径按件」，代码算的是**顶点占比**；且 `int(single*n)`
   截断让 3 顶点件里 2 个单骨（67%）就算刚体。20 个 10 顶点小件全刚体 = 0.7% 顶点 → OK，
   而按件是 20/20 → 早该 FAIL。
4. `part_weight_verdict` 要求「零权重顶点 ≥200 且 == 全件」才判全零件 → **150 顶点的件
   整件零权重**直接漏掉，掉进 partial 分支也不满足（nz < 200），静默 OK。

跑法：`python _rigcheck/test_gate_edge.py -v`
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from bind import bind_gate as bg    # noqa: E402
from pose import pose_sweep as ps    # noqa: E402


def _row(part, klass, p999, spike=0.0, bone="DEF-upper_arm.L", deg=60, ratio=None, **kw):
    r = {"part": part, "class": klass, "p999": p999, "spike_rate": spike,
         "bone": bone, "worst_bone": bone, "x": deg,
         "ratio": ratio if ratio is not None else p999 * 1.1}
    r.update(kw)
    return r


class SpikeHiding(unittest.TestCase):
    """尖刺不能因为「p99.9 不是最坏」就被丢掉。"""

    def test_verdict_sees_spike_on_non_worst_row(self):
        rows = [
            _row("cloth_long_A", "cloth", 2.00, 0.000),   # p99.9 最坏，尖刺干净
            _row("cloth_long_B", "cloth", 1.20, 0.020),   # 尖刺 2% > 0.5% 上限
        ]
        worst, v = ps.verdict(rows, {"skin": 2.0, "hair": 3.0, "cloth": 3.0},
                              {"cloth": 0.005})
        self.assertTrue(v.startswith("FAIL"),
                        "尖刺 2%% 的件被 p99.9 更差的件挡住，判词却是 %r" % v)

    def test_verdict_spike_clean_still_ok(self):
        rows = [_row("cloth_long_A", "cloth", 2.0, 0.001)]
        _w, v = ps.verdict(rows, {"skin": 2.0, "hair": 3.0, "cloth": 3.0}, {"cloth": 0.005})
        self.assertEqual(v, "OK")


class ByPartSpikeHiding(unittest.TestCase):

    def test_by_part_keeps_max_spike(self):
        rows = [
            _row("pA", "cloth", 2.0, 0.000),
            _row("pA", "cloth", 1.1, 0.030),   # 同一件另一根骨/角度上的尖刺
        ]
        out = bg._by_part(rows)
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(out[0]["spike_rate"], 0.03, places=6,
                               msg="同件最高尖刺被丢：%r" % (out[0],))


class RigidPartScale(unittest.TestCase):
    """刚体判据必须按「件」也要按「顶点」，且不能被 int 截断放大。"""

    def test_tiny_part_not_rigid_by_truncation(self):
        # 3 顶点件：1 个单骨（33%）不该算刚体；int(0.95*3)=2 会让 2/3 也算
        _v, _s, rigid = bg.rigid_part_verdict([("p", 1, 3), ("q", 1000, 1000)])
        self.assertNotIn("p", [n for n, _ in rigid], "3 顶点件里 1 个单骨被判刚体")

    def test_many_small_rigid_parts_not_diluted(self):
        rows = [("small_%02d" % i, 10, 10) for i in range(20)] + [("big", 0, 30000)]
        v, share, rigid = bg.rigid_part_verdict(rows)
        self.assertEqual(len(rigid), 20)
        self.assertLess(share, 0.03, "前提：顶点占比确实被稀释到 3% 以下")
        self.assertTrue(v.startswith("FAIL"),
                        "20/20 件全刚体、只因件小就放行：%r share=%.4f" % (v, share))


class ZeroWeightPart(unittest.TestCase):

    def test_small_fully_zero_part_fails(self):
        v, zero, _partial = bg.part_weight_verdict([("tiny", 150, 150)])
        self.assertEqual([n for n, _z, _n in zero], ["tiny"],
                         "150 顶点整件零权重被放过（判词 %r）" % v)
        self.assertTrue(v.startswith("FAIL"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
