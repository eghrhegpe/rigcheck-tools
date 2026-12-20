# -*- coding: utf-8 -*-
"""weight_smooth 的纯函数测试（不跑 bpy）。"""
import unittest

from tools.weight import weight_smooth as ws


def _w(**kw):
    return dict(kw)


class Grade(unittest.TestCase):
    def test_center_takes_full_fac(self):
        self.assertAlmostEqual(ws.grade_factor(0.0, 0.12, 0.5), 0.5)

    def test_edge_returns_one(self):
        # 边界不施力：否则半径边界会造新陡坎（二值减权 6.33× 的尖峰就在这里）
        self.assertAlmostEqual(ws.grade_factor(0.12, 0.12, 0.5), 1.0)

    def test_beyond_edge_clamped(self):
        self.assertAlmostEqual(ws.grade_factor(0.5, 0.12, 0.5), 1.0)

    def test_monotone_rises_to_one(self):
        v = [ws.grade_factor(i * 0.012, 0.12, 0.4) for i in range(11)]
        self.assertEqual(v, sorted(v))

    def test_no_grade_is_binary(self):
        self.assertAlmostEqual(ws.grade_factor(0.0, 0.12, 0.5, grade=False), 0.5)
        # 无 grade 时整片选区都是满 fac（这里只验证「不是渐变」）
        self.assertAlmostEqual(ws.grade_factor(0.0, 0.12, 0.5, grade=False), 0.5)
        self.assertAlmostEqual(ws.grade_factor(0.09, 0.12, 0.5, grade=False), 0.5)

    def test_fac_one_noop(self):
        for i in range(5):
            self.assertAlmostEqual(ws.grade_factor(i * 0.03, 0.12, 1.0), 1.0)


class Adjacency(unittest.TestCase):
    def test_symmetric(self):
        adj = ws.adjacency(3, [(0, 1), (1, 2)])
        self.assertIn(1, adj[0])
        self.assertIn(0, adj[1])
        self.assertIn(2, adj[1])
        self.assertEqual(adj[2], [1])


class Smooth(unittest.TestCase):
    def setUp(self):
        # 链 0-1-2，权重 1.0 / 0.0 / 0.0
        self.w = [_w(a=1.0), _w(b=1.0), _w(c=1.0)]
        self.adj = ws.adjacency(3, [(0, 1), (1, 2)])
        self.sel = [True, True, False]

    def test_normalized(self):
        out = ws.smooth(self.w, self.adj, self.sel, iters=2, lam=0.5)
        for d in out:
            self.assertAlmostEqual(sum(d.values()), 1.0, places=6)

    def test_outside_untouched(self):
        out = ws.smooth(self.w, self.adj, self.sel, iters=2, lam=0.5)
        self.assertEqual(out[2], self.w[2])

    def test_gradient_drops(self):
        e = [(0, 1), (1, 2)]
        g0 = ws.max_gradient(self.w, e, self.sel)
        out = ws.smooth(self.w, self.adj, self.sel, iters=4, lam=0.5)
        self.assertLess(ws.max_gradient(out, e, self.sel), g0)

    def test_zero_iters_identity(self):
        out = ws.smooth(self.w, self.adj, self.sel, iters=0)
        self.assertEqual(out, self.w)


class Gradient(unittest.TestCase):
    def test_flat_is_zero(self):
        w = [_w(a=0.5, b=0.5), _w(a=0.5, b=0.5)]
        self.assertAlmostEqual(ws.max_gradient(w, [(0, 1)], [True, True]), 0.0)

    def test_ignores_outside_sel(self):
        w = [_w(a=1.0), _w(a=0.0)]
        self.assertEqual(ws.max_gradient(w, [(0, 1)], [False, False]), 0.0)

    def test_picks_max(self):
        w = [_w(a=1.0), _w(a=0.9), _w(a=0.2)]
        g = ws.max_gradient(w, [(0, 1), (1, 2)], [True, True, True])
        self.assertAlmostEqual(g, 0.7)


class Rigid(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(ws.rigid_map("a=DEF-x,b=DEF-y"),
                         [("a", "DEF-x", None, 0.06), ("b", "DEF-y", None, 0.06)])

    def test_empty(self):
        self.assertEqual(ws.rigid_map(""), [])
        self.assertEqual(ws.rigid_map(None), [])

    def test_skips_junk(self):
        self.assertEqual(ws.rigid_map("a=DEF-x,,=bad,b="), [("a", "DEF-x", None, 0.06)])

    def test_ramp(self):
        # `@0.20` = 只硬绑 |x|≥0.20 那段，肩缝一头留过渡
        self.assertEqual(ws.rigid_map("a=DEF-x@0.20"), [("a", "DEF-x", 0.20, 0.06)])

    def test_ramp_junk_falls_back_to_full(self):
        self.assertEqual(ws.rigid_map("a=DEF-x@abc"), [("a", "DEF-x", None, 0.06)])


if __name__ == "__main__":
    unittest.main()
