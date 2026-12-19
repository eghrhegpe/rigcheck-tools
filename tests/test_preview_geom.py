"""test_preview_geom.py — 机位几何：正面/侧面/背面互相垂直、默认前向不被上轴吃掉。

这条测试来自一个真 bug：默认正面曾写成"上轴本身"（up=Z → front=+Z），
相机沿 Z 看下去，渲染出空白图，而代码路径完全正常。
"""
import unittest
from preview.preview_geom import view_dirs


class TestPreviewGeom(unittest.TestCase):
    def test_up_z_defaults(self):
        v = view_dirs("Z")
        self.assertEqual(v["front"], (0.0, -1.0, 0.0))
        self.assertEqual(v["back"], (0.0, 1.0, 0.0))
        self.assertEqual(v["side"], (-1.0, 0.0, 0.0))

    def test_up_y_defaults(self):
        v = view_dirs("Y")
        self.assertEqual(v["front"], (-1.0, 0.0, 0.0))

    def test_orthogonal(self):
        for up in ("X", "Y", "Z"):
            for front in ("+X", "-X", "+Y", "-Y", "+Z", "-Z"):
                if {"X", "Y"} <= {up, front[1]}:
                    continue
                v = view_dirs(up, front)
                f, s = v["front"], v["side"]
                self.assertAlmostEqual(sum(a * b for a, b in zip(f, s)), 0.0, places=9)
                self.assertAlmostEqual(sum(a * b for a, b in zip(v["back"], f)), -1.0, places=9)

    def test_front_override(self):
        v = view_dirs("Z", "-Y")
        self.assertEqual(v["front"], (0.0, 1.0, 0.0))
        self.assertEqual(v["side"], (1.0, 0.0, 0.0))

    def test_q34_unit(self):
        v = view_dirs("Z")
        self.assertAlmostEqual(sum(x * x for x in v["q34"]), 1.0, places=9)


if __name__ == "__main__":
    unittest.main(verbosity=2)
