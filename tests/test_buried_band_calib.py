# -*- coding: utf-8 -*-
"""test_buried_band_calib.py — 埋入复采候选下沿标定实验入口的契约测试。

验三件事：
  ① 每个候选下沿都真改到生产同一条路径上（候选数随下沿变化），且跑完把常量与
     `buried_recheck.estimate` 恢复原状；
  ② 下沿 ≥ BURIED_MIN_FRAC 的档位是空带（band_empty），不假装有候选；
  ③ 汇总与 CLI 落盘结构：bounds 行、种子稳定性、precision/recall 明确为 null。
"""
from __future__ import annotations

import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.experiment import buried_band_calib as calib  # noqa: E402
from core import buried_recheck as br  # noqa: E402
from core import buried_sheet as bs  # noqa: E402
from tools.gate import g1gate  # noqa: E402

BOX_V = [(-1, -1, -1), (1, -1, -1), (1, 1, -1), (-1, 1, -1),
         (-1, -1, 1), (1, -1, 1), (1, 1, 1), (-1, 1, 1)]
BOX_F = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]


def _sheet_in_box(path, frac=0.04, s=0.1):
    """闭合盒（s=0.1）+ 一张 y=0 的开放片；片在盒内的面积占比约 frac。"""
    lines = ["v %.6f %.6f %.6f" % (x * s, y * s, z * s) for x, y, z in BOX_V]
    for q in BOX_F:
        lines.append("f " + " ".join(str(i) for i in q))
    half = s                    # 盒内 x 半宽
    total = 2 * half / frac     # 片总宽；占比 = 2*half/total
    # 平移到网格质心落在盒内：512 个细分质心是规则点阵，居中时盒内一列都落不到（实测 frac 0）
    x0, x1 = -total / 2 + 0.05, total / 2 + 0.05
    z = 0.05 * s / 0.1
    b = 8
    pts = [(x0, 0.0, -z), (x1, 0.0, -z), (x1, 0.0, z), (x0, 0.0, z)]
    lines += ["v %.6f %.6f %.6f" % p for p in pts]
    lines.append("f %d %d %d" % (b + 1, b + 2, b + 3))
    lines.append("f %d %d %d" % (b + 1, b + 3, b + 4))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


class BuriedBandCalib(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="buried_calib_")
        self.obj = _sheet_in_box(os.path.join(self.tmp, "sheet.obj"))

    def test_sweep_patches_bounds_and_restores_everything(self):
        before = (bs.BURIED_RECHECK_MIN_FRAC, g1gate.BURIED_RECHECK_MIN_FRAC,
                  br.STAGE1_POINTS, br.STAGE2_POINTS, g1gate.BURIED_RECHECK_MAX_WORK, br.estimate)
        rows = calib.run_file(self.obj, bounds=[0.0, 0.03, 0.045, 0.05], seeds=[66137])
        after = (bs.BURIED_RECHECK_MIN_FRAC, g1gate.BURIED_RECHECK_MIN_FRAC,
                 br.STAGE1_POINTS, br.STAGE2_POINTS, g1gate.BURIED_RECHECK_MAX_WORK, br.estimate)
        self.assertEqual(before, after)
        by = {r["bound"]: r for r in rows}
        self.assertGreaterEqual(by[0.0]["candidates"], 1)
        self.assertGreaterEqual(by[0.03]["candidates"], 1)
        self.assertEqual(by[0.045]["candidates"], 0)
        self.assertTrue(by[0.05]["band_empty"])
        self.assertEqual(by[0.05]["candidates"], 0)
        self.assertFalse(by[0.03]["band_empty"])
        self.assertEqual(len(by[0.03]["pairs"]), by[0.03]["candidates"] - by[0.03]["omitted_pairs"])

    def test_seed_and_density_are_recorded_and_summary_is_honest(self):
        rows = calib.run_file(self.obj, bounds=[0.03], seeds=[66137, 7], reference_density=2)
        self.assertEqual(sorted(r["seed"] for r in rows if r["kind"] == "sweep"), [7, 66137])
        ref = [r for r in rows if r["kind"] == "reference"]
        self.assertEqual(len(ref), 1)
        self.assertEqual(ref[0]["density"], 2)
        s = calib.summarize(rows, bounds=[0.03], seeds=[66137, 7])
        row = s["bounds"]["0.03"]
        self.assertEqual(row["runs"], 2)
        self.assertEqual(row["assets"], 1)
        self.assertEqual(row["assets_with_candidates"], 1)
        self.assertIn("statuses", row)
        self.assertTrue(0.0 <= row["seed_stability"]["pair_status_stable_fraction"] <= 1.0)
        self.assertIsNone(s["ground_truth"]["precision"])
        self.assertIsNone(s["ground_truth"]["recall"])
        self.assertEqual(s["reference"]["agreement"]["compared_pairs"], len(ref[0]["pairs"]))

    def test_cli_writes_json_and_markdown(self):
        j = os.path.join(self.tmp, "out.json")
        m = os.path.join(self.tmp, "out.md")
        rc = calib.main([self.obj, "--bounds", "0.03,0.05", "--seeds", "66137",
                         "--json", j, "--md", m, "--reference-density", "1"])
        self.assertEqual(rc, 0)
        d = json.loads(Path(j).read_text(encoding="utf-8"))
        self.assertEqual(d["experiment"], "buried_band_calib")
        self.assertEqual(sorted(d["summary"]["bounds"]), ["0.03", "0.05"])
        self.assertIsNone(d["summary"]["ground_truth"]["precision"])
        self.assertTrue(any(r["band_empty"] for r in d["results"]))
        md = Path(m).read_text(encoding="utf-8")
        self.assertIn("3%", md)
        self.assertIn("precision", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)