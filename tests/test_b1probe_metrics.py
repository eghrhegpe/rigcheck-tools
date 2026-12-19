"""test_b1probe_metrics.py — 动态眼尺（模块已改名 b1probe/eye_width.py）的已知答案测试（纯 Python，不开 Blender）。

钉住三件：
1. 固定眼框的回归：原图 `b1_v3_on_head_scale295_1024.png` 必须回到 37/31，不是 18/19；
2. 合成双虹膜图：宽度/眼距/眼线高差按构造值读出；
3. 单块图必须报 `ok=False`，不许拿一个 0 当“两眼都测了”。
"""
from __future__ import annotations

import sys
import unittest
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from b1probe import eye_width as metrics  # noqa: E402  （2026-12-13 改名：原 b1probe/metrics.py）

REAL = Path(os.environ.get("RIGCHECK_B1_IMAGE") or
            (HERE / ".work" / "trials" / "t3_features" / "b1_v3_on_head_scale295_1024.png"))


def synthetic(width_l=37, width_r=31, dist=295, y=487, size=1024):
    im = Image.new("RGB", (size, size), (232, 210, 200))
    d = ImageDraw.Draw(im)
    cx = size // 2
    for w, x in ((width_l, cx - dist // 2), (width_r, cx + dist // 2)):
        # 高度取宽度的 1.25；颜色是蓝紫，能过 B>R/G 掩膜
        d.ellipse((x - w // 2, y - int(w * 0.62), x + w // 2, y + int(w * 0.62)),
                  fill=(78, 52, 112))
    return np.asarray(im, dtype=np.float32) / 255.0


class TestMetrics(unittest.TestCase):

    def test_synthetic_known_answers(self):
        d = metrics.measure(synthetic(37, 31, 295))
        self.assertTrue(d["ok"], d)
        self.assertGreaterEqual(d["L"]["width"], 35)
        self.assertGreaterEqual(d["R"]["width"], 29)
        self.assertAlmostEqual(d["eye_dist_px"], 295.0, delta=1.0)
        self.assertAlmostEqual(d["eye_line_dy_px"], 0.0, delta=1.0)
        self.assertAlmostEqual(d["normalized_295"][0], 37.0, delta=0.3)
        self.assertAlmostEqual(d["normalized_295"][1], 31.0, delta=0.3)

    def test_scaled_iris_reads_scaled_width(self):
        base = metrics.measure(synthetic(37, 31, 295))
        big = metrics.measure(synthetic(59, 48, 295))
        self.assertGreater(big["L"]["width"], base["L"]["width"] + 15)
        self.assertGreater(big["R"]["width"], base["R"]["width"] + 10)

    def test_single_component_is_not_ok(self):
        d = metrics.measure(synthetic(37, 31, 295)[:, :512])
        self.assertFalse(d["ok"])

    def test_real_v3_regression(self):
        if not REAL.exists():
            self.skipTest("B1 v3 fixture not present")
        d = metrics.measure_path(REAL)
        self.assertTrue(d["ok"], d)
        self.assertIn(d["L"]["width"], range(35, 41), d)
        self.assertIn(d["R"]["width"], range(29, 35), d)
        self.assertEqual(d["normalized_295"], [37.0, 31.0])


if __name__ == "__main__":
    unittest.main()
