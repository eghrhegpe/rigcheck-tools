# -*- coding: utf-8 -*-
"""mesh_figure 的回归：读入 / 视角 / 截面交线 / 出图 / 参数拒答。

负控重点：
  · 稀疏大面只跨平面一次也只出一条交线（不能把相邻三角的每一对都当独立线段重复计）；
  · 贴合平面的共面三角（全在面上）不出线，不能画成一堆退化线段；
  · 视角基必须是正交单位基（front 朝 +X、右 = −Z，和本仓 OBJ 约定一致）；
  · `--slice-normal` 缺 `--slice-point` 要拒答（rc 2），不能悄悄按原点切。
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "mesh"))
from mesh import mesh_figure as MF   # noqa: E402
from PIL import Image                # noqa: E402

# 立方体 0..10 mm（6 个四边面）+ 12 mm 外一块独立三角鳍
_V = [(0, 0, 0), (10, 0, 0), (10, 10, 0), (0, 10, 0),
      (0, 0, 10), (10, 0, 10), (10, 10, 10), (0, 10, 10),
      (20, 0, 0), (30, 0, 0), (20, 10, 0)]
_F = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8), (9, 10, 11)]


def _write_obj(d, name="syn"):
    p = os.path.join(d, name + ".obj")
    with open(p, "w", encoding="utf-8") as f:
        for x, y, z in _V:
            f.write("v %.6f %.6f %.6f\n" % (x * 0.001, y * 0.001, z * 0.001))
        for q in _F:
            f.write("f " + " ".join(str(i) for i in q) + "\n")
    return p


class TestLoad(unittest.TestCase):
    def test_扇形三角化与计数(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            V, T = MF.load_obj_tris(p)
            self.assertEqual(V.shape, (11, 3))
            self.assertEqual(T.shape, (13, 3))          # 6 四边面 → 12 三角 + 1 鳍
            self.assertEqual(list(T[0]), [0, 3, 2])     # 1 4 3 2 → (1,4,3)(1,3,2)
            self.assertEqual(list(T[1]), [0, 2, 1])

    def test_负索引(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "neg.obj")
            Path(p).write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\n", encoding="utf-8")
            V, T = MF.load_obj_tris(p)
            self.assertEqual(list(T[0]), [0, 1, 2])

    def test_部件号(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            V, T = MF.load_obj_tris(p)
            tc = MF.tri_parts(p, T)
            self.assertEqual(int((tc == 0).sum()), 12)
            self.assertEqual(int((tc == 1).sum()), 1)


class TestView(unittest.TestCase):
    def test_四视图与约定(self):
        t, r, u = MF.view_axes("front")
        self.assertTrue(np.allclose(t, [1, 0, 0]))
        self.assertTrue(np.allclose(r, [0, 0, -1]))
        self.assertTrue(np.allclose(u, [0, 1, 0]))
        self.assertTrue(np.allclose(MF.view_axes("back")[1], [0, 0, 1]))
        self.assertTrue(np.allclose(MF.view_axes("left")[0], [0, 0, 1]))
        self.assertTrue(np.allclose(MF.view_axes("right")[0], [0, 0, -1]))

    def test_任意方向与正交性(self):
        for name in ("front", "back", "left", "right", "iso", "dir:3,4,0", "dir:0,1,0"):
            t, r, u = MF.view_axes(name)
            for v in (t, r, u):
                self.assertAlmostEqual(float(np.linalg.norm(v)), 1.0, places=6)
            self.assertAlmostEqual(float(t @ r), 0.0, places=6)
            self.assertAlmostEqual(float(t @ u), 0.0, places=6)
            self.assertAlmostEqual(float(r @ u), 0.0, places=6)
        t, r, u = MF.view_axes("dir:3,4,0")
        self.assertTrue(np.allclose(t, [0.6, 0.8, 0.0]))

    def test_未知视角拒答(self):
        with self.assertRaises(ValueError):
            MF.view_axes("top-down")
        with self.assertRaises(ValueError):
            MF.view_axes("dir:0,0,0")


class TestSection(unittest.TestCase):
    def test_立方体中切出八段且都在平面上(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            V, T = MF.load_obj_tris(p)
            segs, idx = MF.plane_segments(V, T, (0, 0, 1), (0, 0, 0.005))
            self.assertEqual(len(segs), 8)          # 四条侧边各被 2 个三角穿过
            self.assertEqual(len(idx), 8)
            self.assertTrue(np.allclose(segs[:, :, 2], 0.005))
            self.assertTrue(segs.min() >= -1e-9 and segs.max() <= 0.010 + 1e-9)
            # 每段长度 > 0（不是退化点）
            ln = np.linalg.norm(segs[:, 0] - segs[:, 1], axis=1)
            self.assertTrue((ln > 1e-6).all())

    def test_共面与远离(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            V, T = MF.load_obj_tris(p)
            # 恰好贴底面 z=0：共面三角不出线，只剩 4 条底边（侧三角的交点退化成角点后被去重）
            s0, _ = MF.plane_segments(V, T, (0, 0, 1), (0, 0, 0.0))
            self.assertEqual(len(s0), 4)
            self.assertTrue(np.allclose(s0[:, :, 2], 0.0))
            # 底面以下 / 立方体上方：空
            self.assertEqual(len(MF.plane_segments(V, T, (0, 0, 1), (0, 0, -0.001))[0]), 0)
            self.assertEqual(len(MF.plane_segments(V, T, (0, 0, 1), (0, 0, 0.05))[0]), 0)

    def test_斜切至少有线且都在平面上(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            V, T = MF.load_obj_tris(p)
            n = np.array([1.0, 1.0, 0.0]) / np.sqrt(2.0)
            pt = np.array([0.005, 0.005, 0.005])
            segs, _ = MF.plane_segments(V, T, n, pt)
            self.assertGreaterEqual(len(segs), 2)
            self.assertTrue(np.allclose(segs @ n, float(n @ pt), atol=1e-9))

    def test_零法线拒答(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            V, T = MF.load_obj_tris(p)
            with self.assertRaises(ValueError):
                MF.plane_segments(V, T, (0, 0, 0), (0, 0, 0))


class TestRender(unittest.TestCase):
    def test_出图与高亮像素(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            V, T = MF.load_obj_tris(p)
            out = os.path.join(d, "plain.png")
            st = MF.render(V, T, out, view="front", size=200)
            self.assertEqual(st["faces"], 13)
            self.assertGreater(st["vis"], 0)
            img = Image.open(out).convert("RGB")
            self.assertEqual(img.size, (200, 200))
            a = np.asarray(img)
            self.assertTrue(((a[:, :, 0] == 255) & (a[:, :, 1] == 0)).sum() == 0)   # 没高亮就没有纯红

            out2 = os.path.join(d, "hi.png")
            MF.render(V, T, out2, view="front", size=200, hi=[6], hi_color=(255, 0, 0))   # x=10 面（朝 +X 可见）
            b = np.asarray(Image.open(out2).convert("RGB"))
            self.assertGreater(int(((b[:, :, 0] == 255) & (b[:, :, 1] == 0)).sum()), 20)

    def test_放大特写覆盖更少(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            V, T = MF.load_obj_tris(p)
            full = MF.render(V, T, os.path.join(d, "f.png"), view="front", size=200)
            zoom = MF.render(V, T, os.path.join(d, "z.png"), view="front", size=200,
                             center_mm=(5, 5, 10), span_mm=40)
            self.assertEqual(zoom["span_mm"], 40.0)
            self.assertLessEqual(zoom["vis"], full["vis"])    # 放大只减不增

    def test_截面图落盘(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            V, T = MF.load_obj_tris(p)
            tc = MF.tri_parts(p, T)
            out = os.path.join(d, "sec.png")
            st = MF.render_section(V, T, out, normal=(0, 0, 1), point_mm=(0, 0, 5), tri_comp=tc,
                                   part_colors={0: (255, 0, 0)}, size=200,
                                   segs_marks=[((0, 0, 5), (10, 0, 5), "10mm", (255, 255, 0))])
            self.assertEqual(st["segments"], 8)
            a = np.asarray(Image.open(out).convert("RGB"))
            self.assertGreater(int(((a[:, :, 0] == 255) & (a[:, :, 1] == 0) & (a[:, :, 2] == 0)).sum()), 20)


class TestCli(unittest.TestCase):
    def test_参数解析(self):
        self.assertEqual(MF.parse_part_colors(["0=1,2,3;4=255,88,70"]), {0: (1, 2, 3), 4: (255, 88, 70)})
        mk = MF._parse_marks(["1,2,3,hi,9,8,7"])
        self.assertEqual(mk[0][:4], (1.0, 2.0, 3.0, "hi"))
        self.assertEqual(mk[0][4], (9, 8, 7))
        sg = MF._parse_segs(["0,0,0,10,0,0,label"])
        self.assertEqual(sg[0][0], [0.0, 0.0, 0.0])
        self.assertEqual(sg[0][1], [10.0, 0.0, 0.0])
        self.assertEqual(sg[0][2], "label")

    def test_正常返回0且出两张图(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            r1 = os.path.join(d, "r.png")
            rc = MF.main(["--in", p, "--out", r1, "--view", "front", "--size", "160", "--parts", "auto",
                          "--hi", "0", "--mark", "5,5,10,top"])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.getsize(r1) > 100)
            r2 = os.path.join(d, "s.png")
            rc = MF.main(["--in", p, "--out", r2, "--size", "160",
                          "--slice-normal", "0,0,1", "--slice-point", "0,0,5", "--parts", "auto",
                          "--part-color", "0=255,0,0", "--dot", "0,0,5,x", "--seg", "0,0,5,10,0,5,L"])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.getsize(r2) > 100)

    def test_负值参数不被当选项(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            out = os.path.join(d, "neg.png")
            rc = MF.main(["--in", p, "--out", out, "--size", "120",
                          "--slice-normal", "-0.7071,0.7071,0", "--slice-point", "0.005,0.005,0.005",
                          "--parts", "none"])
            self.assertEqual(rc, 0)
            self.assertTrue(os.path.getsize(out) > 100)

    def test_拒答(self):
        with tempfile.TemporaryDirectory() as d:
            p = _write_obj(d)
            self.assertEqual(MF.main(["--in", os.path.join(d, "nope.obj"), "--out", os.path.join(d, "x.png")]), 2)
            self.assertEqual(MF.main(["--in", p, "--out", os.path.join(d, "y.png"), "--slice-normal", "0,0,1"]), 2)
            self.assertEqual(MF.main(["--in", p, "--out", os.path.join(d, "z.png"), "--view", "bogus"]), 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)