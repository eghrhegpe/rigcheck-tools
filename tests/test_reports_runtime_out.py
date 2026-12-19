"""test_reports_runtime_out.py — 运行时产物不参与「名单缺项」（2026-12-12）。

真树踩坑：`reports/` 根级冻结名单里有 8 个「检查脚本跑过才落」的产物
（`v3d_check.png` / `vmode_flags.png` / `vtabs_config_check.json` …）。旧口径把
「名单里有、盘上没有」一律算缺项 ⇒ 名单随「上次跑没跑」抖动：跑一次翻红怪名单，
删了条目下次一跑又算「新增」。两头都不是事实，只是把确定性换成了时序。

钉三件事：
  1. RUNTIME_OUT ⊆ FROZEN（运行时产物必须仍是冻结件，否则一跑就成「新增」）；
  2. 冻结的运行时产物缺席 → 不计缺项；
  3. 冻结的普通件缺席 → 仍计缺项（否则这条规则整个失效，静默放行）。

跑法：python _rigcheck/run.py selftest --only reports_runtime_out
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.ci import reports_root_baseline as rb  # noqa: E402
import toollint  # noqa: E402


class ReportsRuntimeOut(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "_rigcheck" / "reports").mkdir(parents=True)
        self._old = (rb.FROZEN, getattr(rb, "RUNTIME_OUT", None))

    def tearDown(self):
        rb.FROZEN, rb.RUNTIME_OUT = self._old  # type: ignore[assignment]
        self.tmp.cleanup()

    def _put(self, *names):
        for n in names:
            (self.root / "_rigcheck" / "reports" / n).write_text("x", encoding="utf-8")

    def test_runtime_out_is_frozen(self):
        self.assertTrue(rb.RUNTIME_OUT, "RUNTIME_OUT 不该为空")
        self.assertFalse(set(rb.RUNTIME_OUT) - set(rb.FROZEN),
                         f"运行时产物不在冻结名单里：{sorted(set(rb.RUNTIME_OUT) - set(rb.FROZEN))}")

    def test_absent_runtime_output_not_counted_as_gone(self):
        rb.FROZEN = frozenset({"v3d_check.png", "keeper.json"})
        rb.RUNTIME_OUT = frozenset({"v3d_check.png"})
        self._put("keeper.json")
        added, gone = toollint.check_reports_root_growth(self.root)
        self.assertEqual(added, [])
        self.assertEqual(gone, [])

    def test_absent_plain_file_still_reported(self):
        rb.FROZEN = frozenset({"retired.json", "v3d_check.png"})
        rb.RUNTIME_OUT = frozenset({"v3d_check.png"})
        self._put("v3d_check.png")
        added, gone = toollint.check_reports_root_growth(self.root)
        self.assertEqual(gone, ["retired.json"])

    def test_new_file_outside_frozen_still_reported(self):
        rb.FROZEN = frozenset({"v3d_check.png"})
        rb.RUNTIME_OUT = frozenset({"v3d_check.png"})
        self._put("v3d_check.png", "brand_new.png")
        added, _gone = toollint.check_reports_root_growth(self.root)
        self.assertEqual(added, ["brand_new.png"])


if __name__ == "__main__":
    unittest.main()
