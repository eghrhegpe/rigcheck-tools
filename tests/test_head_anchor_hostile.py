# -*- coding: utf-8 -*-
"""把对抗攻击矩阵钉成回归测试：任何一条变红都说明加固被改回去了。

攻击清单在 head_anchor_hostile.py（按 P0/P1/P2 排，破坏力×命中概率）。
这里只断言"没有红"，并抽两条曾经的漏洞做定点复现，避免整表通过但关键项被弱化。
"""
import os
import sys
import unittest

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path[:0] = [_ROOT, os.path.join(_HERE, "fixtures")]

from head import head_anchor_hostile as H    # noqa: E402
from head.head_anchor_core import anchors  # noqa: E402


class HostileMatrix(unittest.TestCase):
    def test_no_red_in_matrix(self):
        reds = [r for r in H.run() if H.verdict(r).startswith("红")]
        self.assertEqual(reds, [], f"{len(reds)} 条攻击变红")

    def test_arm_not_mistaken_for_hole(self):
        """曾经的真漏洞：T-pose 手臂被当成"洞的回宽"，谷底跳过后锁在手臂下缘（偏 45px）。"""
        body, skin, meta = H.case_arms_same_skin()
        r = anchors(body, skin, "t")
        self.assertTrue(r["ok"])
        self.assertLessEqual(abs(r["y_chin"] - meta["truth"]), 5,
                             f"手臂又被当成下巴了：{r['y_chin']} vs {meta['truth']}")

    def test_wide_headdress_does_not_rebase_thresholds(self):
        """曾经的真漏洞：宽发饰把 fmax 抬高 3.5 倍，阈值整体失真（偏 55px）。"""
        body, skin, meta = H.case_arm_contamination()
        r = anchors(body, skin, "t")
        if r["ok"]:
            self.assertLessEqual(abs(r["y_chin"] - meta["truth"]), 5,
                                 f"发饰把 fmax 带偏了：{r['y_chin']} vs {meta['truth']}")

    def test_rgb_input_is_rejected_with_code(self):
        """3D 输入必须给 P0_SHAPE，而不是让 numpy 抛 ambiguous truth。"""
        body, skin, _ = H.case_grayscale_3d()
        r = anchors(body, skin, "t")
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "P0_SHAPE")

    def test_mismatched_shapes_rejected(self):
        r = anchors(np.ones((20, 20), bool), np.ones((20, 21), bool), "t")
        self.assertEqual(r.get("error"), "P0_SHAPE")

    def test_nan_does_not_warn_or_crash(self):
        """NaN 像素按"不是身体"处理，不许抛 invalid cast 警告刷屏。"""
        import warnings
        body, skin, meta = H.case_nan_float()
        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            r = anchors(body, skin, "t")
        self.assertTrue(r["ok"], "NaN 图不该被打成拒判")
        self.assertLessEqual(abs(r["y_chin"] - meta["truth"]), 5)
        self.assertEqual([str(x.message) for x in w if "invalid value" in str(x.message)], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
