# -*- coding: utf-8 -*-
"""seam_relax 的纯函数测试（不跑 bpy、不起 Blender）。

守的是最容易坏、坏了还不报错的那三处：
  1. `ik_worst_edges` 的文本行解析（改一行 print 格式，整条自动链就静默定位错）；
  2. 开带的 z 区间（写成 z±band 但下沿越过地面，会把脚底当腿段修）；
  3. 接受判据（降幅不够仍写盘 = 假绿）。
"""
import unittest

from seam import seam_relax as sr  

# 真实输出片段（2026-12-10 丛雨刀服 R，两行来自 ik_worst_edges）
WORST_SAMPLE = """WORST R mesh Body edges 2793
E 6.58 mm  l0 12.93   mid(x,y,z)mm [-222.4, -99.1, 114.3]  A [('DEF-shin.R', 0.57), ('DEF-thigh.R.001', 0.2)]  B [('DEF-shin.R', 0.58)]
E 6.48 mm  l0 41.85   mid(x,y,z)mm [-198.2, -106.7, 102.8]  A [('DEF-shin.R', 0.51)]  B [('DEF-shin.R', 0.58)]
"""


class ParseWorst(unittest.TestCase):
    def test_two_lines_kept_in_order(self):
        rows = sr.parse_worst(WORST_SAMPLE)
        self.assertEqual(len(rows), 2)
        self.assertAlmostEqual(rows[0]["delta_mm"], 6.58)
        self.assertAlmostEqual(rows[1]["z"], 102.8)

    def test_mid_coords_split(self):
        r = sr.parse_worst(WORST_SAMPLE)[0]
        self.assertEqual((r["x"], r["y"], r["z"]), (-222.4, -99.1, 114.3))

    def test_garbage_lines_ignored(self):
        self.assertEqual(sr.parse_worst("WORST R mesh Body edges 0\nnot an edge"), [])


class Band(unittest.TestCase):
    def test_centered_on_z(self):
        self.assertEqual(sr.band_from(114.3, 14), (100.3, 128.3))

    def test_floor_does_not_go_below_ground(self):
        # refit 脚底最差边在 z=0：下沿须夹在地面附近，不能变成负几十毫米
        self.assertEqual(sr.band_from(0.0, 14)[0], -3.0)

    def test_min_width_kept(self):
        lo, hi = sr.band_from(0.0, 0.0)
        self.assertGreaterEqual(hi - lo, 8.0)


class Accept(unittest.TestCase):
    def _r(self, mx, p99=1.2, move=40.0):
        return {"abs_max_mm": mx, "abs_p99_mm": p99, "move_mm": move}

    def test_plain_improvement_taken(self):
        ok, why = sr.accept(self._r(6.58), self._r(3.28))
        self.assertTrue(ok)
        self.assertEqual(why, "ok")

    def test_small_gain_rejected(self):
        ok, why = sr.accept(self._r(6.58), self._r(6.30))
        self.assertFalse(ok)
        self.assertEqual(why, "gain_too_small")

    def test_p99_over_gate_rejected(self):
        ok, why = sr.accept(self._r(6.58), self._r(3.00, p99=1.75))
        self.assertFalse(ok)
        self.assertEqual(why, "p99_over_gate")

    def test_follow_lost_rejected(self):
        ok, why = sr.accept(self._r(6.58), self._r(3.00, move=30.0))
        self.assertFalse(ok)
        self.assertEqual(why, "follow_lost")

    def test_missing_reading_rejected(self):
        ok, why = sr.accept(self._r(6.58), {"abs_max_mm": None})
        self.assertFalse(ok)
        self.assertEqual(why, "no_max")

    def test_default_workdir_is_rooted_not_cwd_relative(self):
        self.assertTrue(sr.DEFAULT_WORKDIR.is_absolute())
        self.assertEqual(sr.DEFAULT_WORKDIR.name, "seam_relax")


if __name__ == "__main__":
    unittest.main()
