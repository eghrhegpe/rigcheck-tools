# -*- coding: utf-8 -*-
"""test_edge_metrics.py — 「哪条边被拉长」这把尺子的边界判据（纯 stdlib，不开 Blender）

盯四件事：

1. **档位边界不许飘**：gate=9mm 是「>」不是「≥」，18mm 同理；9.0 必须 ok、9.01 才是橙。
   —— 判词全系统只认这一处 classify，边界一飘，图上和台账会各说各话。
2. **按增量排序、按增量分档，压缩与拉长同权**：24mm 短边拉 22mm 是尖峰，4mm 短边拉 2mm 放行；
   比例分档会把后者误判成尖峰，只取拉长会漏掉 probe_deform 记的压缩边（2026-12-09 定口径的理由）。
3. **汇总数与最大边归属**：max_obj 必须是被拉得最狠那件的名字，空输入不许抛异常。
4. **判词带读数**：caption 必须同时给出红线/橙条数与 max，禁止只给「有问题」这种无数字结论。

跑法：`python _rigcheck/test_edge_metrics.py`
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.viewer import edge_metrics as em


class TestClassify(unittest.TestCase):
    def test_gate_boundary_strict(self):
        self.assertEqual(em.classify(9.0), "ok")        # 恰好 gate 不算超
        self.assertEqual(em.classify(9.01), "orange")
        self.assertEqual(em.classify(18.0), "orange")   # 恰好 2×gate 仍是橙
        self.assertEqual(em.classify(18.01), "red")

    def test_custom_thresholds(self):
        self.assertEqual(em.classify(12.0, gate_mm=6.0, red_mm=24.0), "orange")
        self.assertEqual(em.classify(30.0, gate_mm=6.0, red_mm=24.0), "red")


class TestEdgeRows(unittest.TestCase):
    def test_increment_not_ratio(self):
        rest = [(0, 0, 0), (0.024, 0, 0), (0.010, 0, 0), (0.014, 0, 0)]
        pose = [(0, 0, 0), (0.046, 0, 0), (0.010, 0, 0), (0.016, 0, 0)]
        edges = [(0, 1), (2, 3)]
        rows = em.edge_rows(rest, pose, edges, "skirt_09")
        self.assertEqual(rows[0][0], "skirt_09")
        self.assertAlmostEqual(rows[0][5], 22.0, places=1)   # 24→46，+22mm
        self.assertAlmostEqual(rows[1][5], 2.0, places=1)    # 4→6 是 50% 比例，但只有 +2mm
        self.assertEqual(em.classify(rows[0][5]), "red")
        self.assertEqual(em.classify(rows[1][5]), "ok")      # 比例分档会把它误判成尖峰，增量口径放行
        # 压缩：24mm 压到 2mm，|d|=22mm 同样记尖峰（probe_deform 用 abs）
        self.assertAlmostEqual(em.edge_rows(rest, [(0, 0, 0), (0.002, 0, 0), (0.010, 0, 0), (0.012, 0, 0)],
                                            [(0, 1)], "c")[0][5], 22.0, places=1)

    def test_bad_index_skipped(self):
        rows = em.edge_rows([(0, 0, 0)], [(0, 0, 0)], [(0, 9)], "x")
        self.assertEqual(rows, [])

    def test_sorted_desc(self):
        rest = [(0, 0, 0), (0.01, 0, 0), (0.02, 0, 0), (0.03, 0, 0)]
        pose = [(0, 0, 0), (0.02, 0, 0), (0.05, 0, 0), (0.033, 0, 0)]
        rows = em.edge_rows(rest, pose, [(0, 1), (0, 2), (0, 3)], "c")
        self.assertEqual([round(r[5], 1) for r in rows], [30.0, 10.0, 3.0])


class TestSummarize(unittest.TestCase):
    def test_counts_and_max_owner(self):
        rows = [("a", 0, 1, 10.0, 32.0, 22.0),
                ("b", 0, 1, 8.0, 18.5, 10.5),
                ("b", 1, 2, 6.0, 7.0, 1.0)]
        s = em.summarize(rows)
        self.assertEqual((s["red"], s["orange"]), (1, 1))
        self.assertEqual(s["max_obj"], "a")
        self.assertAlmostEqual(s["max_mm"], 22.0, places=2)

    def test_empty(self):
        s = em.summarize([])
        self.assertEqual((s["red"], s["orange"], s["max_mm"]), (0, 0, 0.0))

    def test_caption_has_numbers(self):
        s = em.summarize([("a", 0, 1, 24.0, 46.3, 22.3)])
        c = em.caption(s, "现状")
        self.assertIn("红线 1", c)
        self.assertIn("22.3", c)
        self.assertIn("a", c)


class TestBarycenter(unittest.TestCase):
    def test_average(self):
        c = em.barycenter([(0, 0, 0), (1, 2, 3)])
        self.assertAlmostEqual(c[0], 0.5)
        self.assertEqual(c, (0.5, 1.0, 1.5))

    def test_empty(self):
        self.assertEqual(em.barycenter([]), (0.0, 0.0, 0.0))


if __name__ == "__main__":
    unittest.main(verbosity=2)
