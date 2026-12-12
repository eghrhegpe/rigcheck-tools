# -*- coding: utf-8 -*-
"""发饰形状的三项锚点：cx / 下巴 / 肩线，跨 4 头型 × 2 世界 × 6 发饰。

为什么单独一个测试文件：`head_anchor_golden.json` 的 120 张**没有一张带发饰**，
而 ACG 资产几乎都有单侧刘海或双马尾。缺这一维的后果实测过两次：

  1. cx 从 body 口径换成皮肤口径，120 张 golden "零变化"——盖不到；
  2. `face_med = median(skin 每行宽)` 在 WA（脖子涂肤色）下被脖子拉低，
     侧位大变饰行 `wb` 超阈值 → 肩线判进头里，误差 −95 ~ −117px，
     `face_max` 连带被截到 41–52（正常 ≈80）。

改成 75 分位后：192/192 判出、肩线最大误差 1px。
"""
import os
import sys
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
sys.path[:0] = [str(_ROOT), str(_ROOT / "head")]

import head_hair_shape_probe as P  # noqa: E402


class HeadHairShape(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = P.run(192)
        cls.summary = P.summarize(cls.rows)

    def test_every_case_judged(self):
        """6 种发饰里不许再有拒判：twintail/单侧刘海/侧位大披发都要判得出。"""
        fails = [(r["k"], r["hair"], r["family"], r["world"], r["fail"])
                 for r in self.rows if "fail" in r]
        self.assertEqual(fails, [], f"{len(fails)} 张拒判：{fails}")

    def test_cx_ok_across_all_hair(self):
        bad = [(r["k"], r["hair"], r["cx_err"], r["cx_tol"])
               for r in self.rows if "fail" not in r and abs(r["cx_err"]) > r["cx_tol"]]
        self.assertEqual(bad, [], f"cx 超 5% 脸宽：{bad}")

    def test_chin_ok_across_all_hair(self):
        bad = [(r["k"], r["hair"], r["chin_err"])
               for r in self.rows if "fail" not in r and abs(r["chin_err"]) > 3]
        self.assertEqual(bad, [], f"下巴偏差 >3px：{bad}")

    def test_shoulder_ok_across_all_hair(self):
        """重点：侧位大披发（prop_left/right）在 WA 下曾偏 95–117px。"""
        bad = [(r["k"], r["hair"], r["world"], r["sh_err"])
               for r in self.rows if "fail" not in r and abs(r["sh_err"]) > 8]
        self.assertEqual(bad, [], f"肩线偏差 >8px：{bad}")
        worst = max(abs(r["sh_err"]) for r in self.rows if "fail" not in r)
        self.assertLessEqual(worst, 3, f"肩线最大误差 {worst}px，超出常态（应 ≤1–2）")

    def test_groups_are_orthogonal(self):
        """族与世界必须正交——否则量出来的差异分不清是头型还是发饰造成的。"""
        cells = {}
        for r in self.rows:
            cells.setdefault((r["family"], r["world"]), set()).add(r["hair"])
        for cell, hairs in cells.items():
            self.assertEqual(len(hairs), len(P.HAIRS), f"{cell} 只覆盖了 {sorted(hairs)}")


if __name__ == "__main__":
    unittest.main()
