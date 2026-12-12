# -*- coding: utf-8 -*-
"""test_part_sheet.py — 页眉信息契约：有 asset/sha 就上，没有就不编；版面高度随页眉长。"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent.parent
import sys; sys.path.insert(0, str(HERE))
import registry
def _find(n): return registry.find_script(HERE, n)


def _panel(i, verdict="PASS", mm=3.0):
    return {
        "meta_idx": i, "part": "head", "label": "头", "desc": "测试件", "view": "front",
        "rec": {"part": "head", "part_idx": i, "label": "头", "motion": ["yaw", "z"], "dir": "+",
                "bone": "DEF-head", "side": "-", "deg": 30, "axis": "Z", "max_mm": mm,
                "p99_mm": mm, "over": 0, "worst": "rest", "verdict": verdict,
                "cluster_n": 1, "blame": "-", "blame_dw": 0.0},
        "files": {"front": "p%d.png" % i}, "overlay": {"front": {}},
    }


class PartSheetHeader(unittest.TestCase):
    def _run(self, extra):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            Image.new("RGB", (60, 90), (200, 200, 200)).save(d / "p0.png")
            js = {"gate_mm": 9.0, "height_m": 1.2, "failed_total": 0, "rows_total": 1,
                  "parts": []}
            js.update(extra)
            (d / "part_suite.json").write_text(json.dumps(js), encoding="utf-8")
            (d / "panels.json").write_text(json.dumps({"panels": [_panel(0)], "gate_mm": 9.0}),
                                           encoding="utf-8")
            r = subprocess.run([sys.executable, str(_find("part_sheet.py")), "--dir", str(d)],
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = Image.open(d / "sheet_difficulty.png")
            return out.copy()

    def test_header_uses_asset_and_sha_when_present(self):
        out = self._run({"asset": "koharu", "source_sha8": "8ba8cc77"})
        # 页眉存在 → 顶栏至少 56px（标题 20 + 抬头 14 + 留白）；也只是自证「有抬头」，不做 OCR。
        self.assertGreaterEqual(out.height, 430 + 56)

    def test_header_renders_without_sha_too(self):   # 缺 sha 不报错、也不缩版面
        out = self._run({})
        self.assertGreaterEqual(out.height, 430 + 56)


if __name__ == "__main__":
    unittest.main()
