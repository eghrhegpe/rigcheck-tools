"""test_tear_pred.py — 撕裂预判的权重跳变度量（不动画也能算出边两端是否走不同骨）。"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.weight import weight_tear_pred as tp


class WeightJumpTest(unittest.TestCase):
    def test_same_weights_zero(self):
        w = {"a": 1.0}
        self.assertAlmostEqual(tp.wjump(w, w), 0.0)

    def test_disjoint_bones_one(self):
        self.assertAlmostEqual(tp.wjump({"a": 1.0}, {"b": 1.0}), 1.0)

    def test_half_shift(self):
        self.assertAlmostEqual(tp.wjump({"a": 1.0}, {"a": 0.5, "b": 0.5}), 0.5)


if __name__ == "__main__":
    unittest.main()
