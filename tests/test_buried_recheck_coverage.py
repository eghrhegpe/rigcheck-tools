# -*- coding: utf-8 -*-
"""test_buried_recheck_coverage.py — 埋入复采两段区间覆盖率审计的契约测试。

验三件事：
  ① 合成几何的真值面积占比与解析式一致（大样本估计落在真值 ±0.005 内）；
  ② 审计输出结构完整，各项计数闭合；
  ③ 真值 5% 时 above/below/uncertain 三态计数之和等于 trials。
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core import buried_recheck as br  # noqa: E402
from core import buried_sheet as bs  # noqa: E402
from diagnostics.experiment import buried_recheck_coverage as cov  # noqa: E402


class BuriedRecheckCoverage(unittest.TestCase):
    def test_synthetic_truth_matches_measurement(self):
        sheet, box = cov.synth_triangles(0.04)
        occ = lambda pts, tris: bs._points_in_closed_shell(pts, tris)
        est = br.estimate(sheet, box, occ, n=20000, seed=123, prefilter=False)
        self.assertAlmostEqual(est["frac"], 0.04, delta=0.005)

    def test_audit_row_is_complete_and_counts_close(self):
        row = cov.audit(0.05, trials=8)
        for key in ("p", "statuses", "stage1_coverage", "final_coverage",
                    "stage2_conditional", "single_stage", "mean_samples",
                    "wrong_decisive", "wrong_decisive_rate"):
            self.assertIn(key, row)
        self.assertEqual(sum(row["statuses"].values()), 8)
        self.assertGreaterEqual(row["stage1_coverage"], 0.0)
        self.assertLessEqual(row["stage1_coverage"], 1.0)
        self.assertLessEqual(row["stage2_conditional"]["reached"], 8)
        self.assertIn("coverage", row["single_stage"])
        self.assertIn("wrong_decisive", row["single_stage"])
        self.assertLessEqual(row["wrong_decisive"], 8)
        self.assertGreater(row["mean_samples"], 0.0)

    def test_cli_writes_json_and_markdown(self):
        tmp = Path(os.environ.get("TMPDIR") or "/tmp")
        j, m = str(tmp / "cov_test.json"), str(tmp / "cov_test.md")
        rc = cov.main(["--grid", "0.04,0.05", "--trials", "4", "--json", j, "--md", m])
        self.assertEqual(rc, 0)
        text = Path(j).read_text(encoding="utf-8")
        self.assertIn("buried_recheck_coverage", text)
        md = Path(m).read_text(encoding="utf-8")
        self.assertIn("覆盖率", md)
        self.assertIn("5%", md)


if __name__ == "__main__":
    unittest.main(verbosity=2)