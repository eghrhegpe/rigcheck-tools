# -*- coding: utf-8 -*-
"""test_weight_ops.py — 共享算子的口径网（2026-12-10 三十八轮，纯 stdlib）。

抽共享最容易出的两种事故，这里各钉一条：
1. **抽完行为变了**：`smooth` 的自权重、归一、下限必须与抽取前逐位一致，否则所有历史读数
   都换了口径却没人知道 → 用固定输入比数值。
2. **抽完少了口气**：`objects_by_prefix` 空集必须炸（EMPTY-MATCH），不许静默回落。

跑法：`python _rigcheck/test_weight_ops.py -v`
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tools.weight import weight_ops as wo    # noqa: E402


class _V:
    def __init__(self, n):
        self.n = n


class _Data:
    def __init__(self, n):
        self.vertices = [_V(0)] * n


class _Ob:
    def __init__(self, name, n=4, kind="MESH"):
        self.name = name
        self.type = kind
        self.data = _Data(n)


class Islands(unittest.TestCase):

    def test_two_islands(self):
        # 0-1-2 一串，3-4 一串
        isl = wo.islands(5, [(0, 1), (1, 2), (3, 4)])
        self.assertEqual(sorted(sorted(v) for v in isl.values()), [[0, 1, 2], [3, 4]])

    def test_singleton_kept(self):
        isl = wo.islands(3, [])
        self.assertEqual(len(isl), 3, "孤立顶点必须各成一个岛，不能被丢掉")

    def test_adjacency_symmetric(self):
        class E:
            def __init__(self, a, b):
                self.vertices = (a, b)

        class M:
            edges = [E(0, 1), E(1, 2)]
            vertices = [0, 0, 0]

        nbr = wo.adjacency(M())
        self.assertEqual(nbr[0], {1})
        self.assertEqual(nbr[2], {1})


class Smooth(unittest.TestCase):

    def _W(self):
        return [{"a": 1.0}, {"b": 1.0}, {"a": 0.5, "b": 0.5}]

    def test_smoothing_is_normalized_and_bounded(self):
        W = wo.smooth(self._W(), [{1}, {0, 2}, {1}], iters=3, self_w=0.8)
        for w in W:
            self.assertAlmostEqual(sum(w.values()), 1.0, places=9)
            for v in w.values():
                self.assertGreaterEqual(v, 0.0)

    def test_zero_iters_is_identity(self):
        W = self._W()
        out = wo.smooth([dict(w) for w in W], [{1}, {0, 2}, {1}], iters=0)
        self.assertEqual(out, W)

    def test_subset_untouched(self):
        W = self._W()
        wo.smooth(W, [{1}, {0, 2}, {1}], iters=2, self_w=0.6, subset=[0, 1])
        self.assertEqual(W[2], {"a": 0.5, "b": 0.5}, "subset 外的顶点被改了")

    def test_isolation_keeps_weights(self):
        W = [{"a": 1.0}]
        out = wo.smooth(W, [set()], iters=5)
        self.assertEqual(out[0], {"a": 1.0}, "孤立顶点不能因为邻居为空被清空权重")

    def test_self_weight_extremes(self):
        W = [{"a": 1.0}, {"b": 1.0}]
        nbr = [{1}, {0}]
        out = wo.smooth([dict(w) for w in W], nbr, iters=1, self_w=1.0)
        self.assertEqual(out, W, "self_w=1 应完全不交换")
        out = wo.smooth([dict(w) for w in W], nbr, iters=1, self_w=0.0)
        # 完全交给邻居均值：0 号点的 a 权重被清零（低于下限），只剩邻居的 b
        self.assertEqual(out[0], {"b": 1.0})


class Selector(unittest.TestCase):

    def test_empty_prefix_raises(self):
        objs = [_Ob("skin_肌_01"), _Ob("cloth_top_服_02")]
        with self.assertRaises(SystemExit):
            wo.objects_by_prefix(objs, ["torso_"], where="unit")

    def test_lenient_returns_empty(self):
        objs = [_Ob("skin_肌_01")]
        self.assertEqual(wo.objects_by_prefix(objs, ["nope"], strict=False), [])

    def test_prefix_hits(self):
        objs = [_Ob("cloth_top_服_01"), _Ob("cloth_top_服_02"), _Ob("cloth_top_袖子_03")]
        got = wo.objects_by_prefix(objs, ["cloth_top_服"])
        self.assertEqual([o.name for o in got], ["cloth_top_服_01", "cloth_top_服_02"])

    def test_min_verts_filters(self):
        objs = [_Ob("a", n=0)]
        with self.assertRaises(SystemExit):
            wo.objects_by_prefix(objs, ["a"], min_verts=1)


class Normalize(unittest.TestCase):

    def test_floor_drops_dust(self):
        w = wo.normalize({"a": 0.9999, "b": 0.00001})
        self.assertEqual(list(w), ["a"])

    def test_empty_stays_empty(self):
        self.assertEqual(wo.normalize({}), {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
