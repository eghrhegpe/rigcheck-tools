# -*- coding: utf-8 -*-
import json
import os
import tempfile
import unittest
from pathlib import Path
from core import status_scan


class TestStatusExternalReports(unittest.TestCase):
    def test_renders_under_external_reports_root_does_not_crash_and_marks_available(self):
        with tempfile.TemporaryDirectory() as td:
            tool = Path(td) / "tool"; tool.mkdir()
            lib = Path(td) / "lib"; d = lib / "角色甲"; d.mkdir(parents=True)
            rep = Path(td) / "reports"
            (rep / "part" / "角色甲").mkdir(parents=True)
            (rep / "part" / "角色甲" / "foo_parts.json").write_text("{}", encoding="utf-8")
            pdir = rep / "角色甲_parts"; pdir.mkdir(parents=True)
            (pdir / "body_front.png").write_bytes(b"png")
            (pdir / "tag_meta.json").write_text(json.dumps(
                {"tag": "body", "pngs": ["body_front.png"]}), encoding="utf-8")
            orig = status_scan.reports_root
            status_scan.reports_root = lambda tool_root=None: rep
            try:
                out = status_scan._renders_for(lib, d, {}, tool_root=tool)
            finally:
                status_scan.reports_root = orig
            part = next(r for r in out if r["role"] == "part")
            self.assertTrue(part["available"])
            self.assertEqual(part["path"], "_rigcheck/reports/part/角色甲/foo_parts.json")
            self.assertEqual(part["url"], "/" + part["path"])
            cover = next(r for r in out if r["role"] == "cover")
            self.assertTrue(cover["available"])
            self.assertEqual(cover["path"], "_rigcheck/reports/角色甲_parts/body_front.png")
            self.assertEqual(cover["url"], "/" + cover["path"])
            # 缺报告时保持 available=False，不得因相对化崩溃
            (rep / "part" / "角色甲" / "foo_parts.json").unlink()
            status_scan.reports_root = lambda tool_root=None: rep
            try:
                out2 = status_scan._renders_for(lib, d, {}, tool_root=tool)
            finally:
                status_scan.reports_root = orig
            part2 = next(r for r in out2 if r["role"] == "part")
            self.assertFalse(part2["available"])
            self.assertIsNone(part2["path"])


if __name__ == "__main__":
    unittest.main()
