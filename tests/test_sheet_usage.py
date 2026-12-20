# -*- coding: utf-8 -*-
"""test_sheet_usage.py — 用量台账四条契约

1. 出图成功记一行（caller/mode/out/sha/rows 齐）；
2. 出图失败不记（失败不是「用过」）；
3. env 覆盖账本路径，测试不污染生产账；
4. 汇总按 caller 聚合，半截行不炸。
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.viewer import sheet as S            # noqa: E402
from tools.viewer import sheet_usage as U      # noqa: E402

FIXTURE = HERE / "reports" / "fixtures" / "shots" / "contact_test" / "contact_index.json"


class Record(unittest.TestCase):
    def test_default_location_and_legacy_checkout(self):
        with tempfile.TemporaryDirectory() as td:
            reports = Path(td)
            new = reports / "sheet" / "usage.jsonl"
            old = reports / "sheet_usage.jsonl"
            self.assertEqual(U.usage_path(reports), new)
            old.touch()
            self.assertEqual(U.usage_path(reports), old)
            new.parent.mkdir()
            new.touch()
            self.assertEqual(U.usage_path(reports), new)

    def test_success_row(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "sheet.png"
            out.write_bytes(b"png")           # 只要存在，哈希就有内容
            idx = Path(td) / "idx.json"
            idx.write_text(json.dumps({"rows": [1, 2, 3], "columns": ["a"]}), encoding="utf-8")
            old = os.environ.get("RIGCHECK_SHEET_USAGE")
            os.environ["RIGCHECK_SHEET_USAGE"] = str(Path(td) / "usage.jsonl")
            os.environ["RIGCHECK_SHEET_USAGE_SCOPE"] = "all"      # 临时目录不在仓内，测试要显式开
            try:
                S._record_use("index", str(out), "unit", str(idx), 430)
            finally:
                os.environ.pop("RIGCHECK_SHEET_USAGE_SCOPE", None)
                if old is None:
                    os.environ.pop("RIGCHECK_SHEET_USAGE", None)
                else:
                    os.environ["RIGCHECK_SHEET_USAGE"] = old
            rows = U.load(Path(td) / "usage.jsonl")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["caller"], "unit")
            self.assertEqual(rows[0]["mode"], "index")
            self.assertEqual(rows[0]["rows"], 3)
            self.assertEqual(rows[0]["info_w"], 430)
            self.assertTrue(rows[0]["sha"])

    def test_out_of_repo_is_skipped(self):
        """仓外（/tmp）产物默认不记：测试/探针不该灌进生产频率账。"""
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "x.png"
            out.write_bytes(b"png")
            old = os.environ.get("RIGCHECK_SHEET_USAGE")
            os.environ["RIGCHECK_SHEET_USAGE"] = str(Path(td) / "usage.jsonl")
            os.environ.pop("RIGCHECK_SHEET_USAGE_SCOPE", None)
            try:
                S._record_use("index", str(out), "outside")
            finally:
                if old is None:
                    os.environ.pop("RIGCHECK_SHEET_USAGE", None)
                else:
                    os.environ["RIGCHECK_SHEET_USAGE"] = old
            self.assertEqual(U.load(Path(td) / "usage.jsonl"), [])

class EndToEnd(unittest.TestCase):
    def test_cli_success_records_and_failure_does_not(self):
        if not FIXTURE.exists():
            self.skipTest("缺 fixture（外部读数未 checkout，测试前提不成立）：reports/fixtures/shots/contact_test/contact_index.json")
        with tempfile.TemporaryDirectory() as td:
            env = dict(os.environ, RIGCHECK_SHEET_USAGE=str(Path(td) / "usage.jsonl"),
                       RIGCHECK_SHEET_USAGE_SCOPE="all")
            ok = subprocess.run([sys.executable, str(HERE / "tools/viewer/sheet.py"), "--index", str(FIXTURE),
                                 "--out", str(Path(td) / "ok.png"), "--tile-w", "240",
                                 "--caller", "unit_e2e"],
                                capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(ok.returncode, 0, ok.stderr[-400:])
            # 缺 rows/columns → rc=2，不记账
            bad_idx = Path(td) / "bad.json"
            bad_idx.write_text("{}", encoding="utf-8")
            bad = subprocess.run([sys.executable, str(HERE / "tools/viewer/sheet.py"), "--index", str(bad_idx),
                                  "--out", str(Path(td) / "bad.png"), "--caller", "unit_bad"],
                                 capture_output=True, text=True, env=env, timeout=60)
            self.assertNotEqual(bad.returncode, 0)
            rows = U.load(Path(td) / "usage.jsonl")
            self.assertEqual([r["caller"] for r in rows], ["unit_e2e"])


class Summary(unittest.TestCase):
    def test_group_and_tolerate_junk(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "usage.jsonl"
            p.write_text("\n".join([
                json.dumps({"ts": "2026-12-09T10:00:00", "caller": "a", "mode": "index"}),
                json.dumps({"ts": "2026-12-09T11:00:00", "caller": "a", "mode": "index"}),
                json.dumps({"ts": "2026-12-09T09:00:00", "caller": "b", "mode": "panels"}),
                "{半截行",
            ]) + "\n", encoding="utf-8")
            s = U.summarize(U.load(p))
            self.assertEqual(s["total"], 3)
            self.assertEqual(s["by_caller"]["a"]["calls"], 2)
            self.assertEqual(s["by_caller"]["a"]["last"], "2026-12-09T11:00:00")
            self.assertEqual(s["by_mode"]["panels"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
