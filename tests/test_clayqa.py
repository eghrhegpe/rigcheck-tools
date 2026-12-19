#!/usr/bin/env python3
"""clayqa 读数口径自检（2026-12-08）。

三条不变量：
  ① 画高占比按**高度**算（86.9% 是正交 1.15 margin 的预期值），不是面积占比；
  ② 左右对称的剪影镜像 IoU 必须 = 1.0，单侧伸出的形状必须明显小于 1；
  ③ 每列读数都带 framing_rev 与「测什么/不能判什么」注释，缺一列就算回归。
"""
import os
import sys
import tempfile
import unittest

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from tools.viewer import clayqa as C  # noqa: E402


def _png(mask, name):
    img = Image.fromarray((~mask * 255).astype(np.uint8))
    d = tempfile.mkdtemp()
    p = os.path.join(d, name)
    img.save(p)
    return p


class TestClayQA(unittest.TestCase):
    def test_symmetric_silhouette(self):
        m = np.zeros((1024, 1024), dtype=bool)
        m[68:958, 300:724] = True
        r = C._metrics(_png(m, "sym.png"))
        self.assertEqual(r["framing"]["fill_height_pct"], 86.9)
        self.assertEqual(r["silhouette"]["mirror_iou"], 1.0)
        self.assertEqual(r["silhouette"]["components"], 1)
        self.assertFalse(r["framing"]["clipped"])
        self.assertEqual(r["framing_rev"], C.FRAMING_REV)

    def test_asymmetric_silhouette(self):
        m = np.zeros((1024, 1024), dtype=bool)
        m[68:958, 300:650] = True
        m[500:900, 650:900] = True        # 单侧伸出的长条（类似单边辫子）
        r = C._metrics(_png(m, "asym.png"))
        self.assertLess(r["silhouette"]["mirror_iou"], 0.8)

    def test_hole_counted(self):
        """环状剪影：中间一个空腔必须被数成 1 个透光洞，且面积占比≈(200/1024)^2≈3.8%。"""
        m = np.zeros((1024, 1024), dtype=bool)
        m[200:824, 200:824] = True
        m[412:612, 412:612] = False
        r = C._metrics(_png(m, "ring.png"))
        self.assertEqual(r["silhouette"]["holes"], 1)
        self.assertAlmostEqual(r["silhouette"]["hole_area_pct"], 3.8, delta=0.2)

    def test_dir_stem_inferred_when_dirname_differs(self):
        """`--outdir /tmp/x` 时目录名 ≠ 文件 stem：必须扫 *_front.png 反推，
        不能拿目录名拼文件名（2026-12-09 端到端实测：静默读成 views={}）。"""
        m = np.zeros((1024, 1024), dtype=bool)
        m[68:958, 300:724] = True
        d = tempfile.mkdtemp(prefix="shots_probe_")
        Image.fromarray((~m * 255).astype(np.uint8)).save(
            os.path.join(d, "asset_front.png"))
        r = C.measure_dir(d)
        self.assertIn("front", r["views"])
        self.assertEqual(r["views"]["front"]["framing"]["fill_height_pct"], 86.9)

    def test_columns_annotated(self):
        for k in ("silhouette.fill_height_pct", "silhouette.mirror_iou",
                  "gray.blown", "gray.detail_energy"):
            self.assertIn(k, C.COLUMNS)
            self.assertTrue(C.COLUMNS[k]["measures"])
            self.assertTrue(C.COLUMNS[k]["cannot"])
            self.assertEqual(C.COLUMNS[k]["rev"], C.FRAMING_REV)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    sys.exit(0 if unittest.main(exit=False, verbosity=2).result.wasSuccessful() else 1)
