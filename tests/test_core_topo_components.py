"""core.topo.components 必须吃 set 也能吃 list（rigfit 读数把边集当 set 传过一次）。

2026-12-13 CI 第 28 步 ERROR：test_rigfit_readout → TypeError: int() argument ... not 'set'。
根因是 core/topo.py 直接 np.asarray(edges)，set 不能转数组；调用方形状没统一。
修法：入口把 set/frozenset 归一成排序后的 list（结果与 list 输入逐位相同）。
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.topo import components


class TestComponentsInputShapes(unittest.TestCase):

    def test_list_input(self):
        labels, sizes = components(4, [(0, 1), (2, 3)])
        self.assertEqual(len(labels), 4)
        self.assertEqual(sorted(sizes.tolist()), [2, 2])

    def test_set_input_same_result(self):
        base, bsz = components(4, [(0, 1), (2, 3)])
        labels, sizes = components(4, {(0, 1), (2, 3)})
        self.assertEqual(labels.tolist(), base.tolist())
        self.assertEqual(sizes.tolist(), bsz.tolist())

    def test_empty_edges(self):
        labels, sizes = components(3, [])
        self.assertEqual(len(labels), 3)
        self.assertEqual(sorted(sizes.tolist()), [1, 1, 1])

    def test_chain(self):
        labels, sizes = components(4, [(0, 1), (1, 2), (2, 3)])
        self.assertEqual(len(set(labels.tolist())), 1)
        self.assertEqual(sizes.tolist(), [4])


if __name__ == "__main__":
    unittest.main()
