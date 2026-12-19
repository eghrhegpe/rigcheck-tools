#!/usr/bin/env python
"""test_dead_evidence_report.py — 死证据清单与闸门必须读同一句话（2026-12-08）。

起因是实测分叉：`docs_lint` 的闸口径放宽后已降到 16 项，清单却还在报
「未销账 2 处」——因为清单自己抄了一份 `_walk_pointers`，没跟豁免。
这批测试钉住三件事：
  ① 清单行数与闸门 `dead_evidence` 逐条一致（新指针形态只许加一处）；
  ② 豁免（规则语境 / `.work` 活件 / 正文自陈）清单同样认；
  ③ 清单自己不再存在第二份扫描实现（防回潮）。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.reports import dead_evidence_report as R
from infrastructure.docs import docs_lint as L


class ScanAllSingleSourceTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "docs").mkdir()
        (self.root / "_rigcheck" / "reports").mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def _doc(self, name: str, body: str) -> Path:
        p = self.root / "docs" / name
        p.write_text(body, encoding="utf-8")
        return p

    def test_scan_all_matches_gate(self):
        """清单与闸门对同一篇文档给出同一组指针（含行号）。"""
        self._doc("100-a.md", "读数落 `reports/lost1.json`。\n")
        text = (self.root / "docs" / "100-a.md").read_text(encoding="utf-8")
        gate = L.dead_evidence(self.root, "docs/100-a.md", text)
        rows = R.scan_all(self.root)
        self.assertEqual(["lost1.json"], gate)
        self.assertEqual([("docs/100-a.md", "lost1.json", 1)],
                         [(r["doc"], r["pointer"], r["line_no"]) for r in rows])
        self.assertEqual([("docs/100-a.md", "lost1.json")],
                         [(r["doc"], r["pointer"]) for r in R.scan_unsettled(self.root)])

    def test_scan_all_skips_rule_context(self):
        """规则语境（命名白名单）不是债——清单也得认这条豁免。"""
        self._doc("100-b.md",
                  "`--register` 只认 `reports/bindgate/` 与 `_rigcheck/reports/bindgate/`；"
                  "`docs/`、`/tmp` 一律拒。\n")
        self.assertEqual([], R.scan_all(self.root))

    def test_scan_all_skips_bare_name_backed_by_work_path(self):
        """本篇给了在盘 `.work` 全路径时，上文裸名不算债。"""
        (self.root / "_rigcheck" / ".work" / "trials" / "t").mkdir(parents=True)
        (self.root / "_rigcheck" / ".work" / "trials" / "t" / "m.json").write_text("{}", encoding="utf-8")
        self._doc("100-c.md",
                  "读数 `m.json`。\n\n- 全路径：`_rigcheck/.work/trials/t/m.json`\n")
        self.assertEqual([], R.scan_all(self.root))

    def test_declared_pointer_is_tagged_not_unsettled(self):
        """正文自陈的死指针清单里留档但标 `self_declared`，不计未销账。"""
        self._doc("100-d.md", "读数落 `reports/gone2.json`，该读数已出库（按 219），结论按已转述读。\n")
        rows = R.scan_all(self.root)
        self.assertEqual(1, len(rows))
        self.assertTrue(rows[0]["self_declared"])
        self.assertEqual([], R.scan_unsettled(self.root))

    def test_report_has_no_second_walker(self):
        """防回潮：清单不许再自带一份指针扫描实现（分叉就是从这里来的）。"""
        self.assertFalse(hasattr(R, "_walk_pointers"),
                         "dead_evidence_report 又抄了一份扫描实现——口径会与 docs_lint 分叉")


if __name__ == "__main__":
    unittest.main(verbosity=2)
