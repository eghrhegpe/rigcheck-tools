# -*- coding: utf-8 -*-
"""guard 缓存的两条口径（2026-12-06）：HEAD 变了旧判词作废；子集跑不许覆盖全量缓存。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from infrastructure.lint import guard


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.rep = Path(self.td.name)
        self._p = mock.patch.object(guard, "REPORTS", self.rep)
        self._p.start()

    def tearDown(self):
        self._p.stop()
        self.td.cleanup()

    def _write(self, head, verdict="GUARD_BLOCKED"):
        (self.rep / "guard.json").write_text(json.dumps(
            {"ts": "2026-12-06T19:03:00", "verdict": verdict, "head": head, "rows": [{}]}), encoding="utf-8")

    def test_same_head_reports_verdict(self):
        self._write("abc1234")
        with mock.patch.object(guard, "_head", return_value="abc1234"):
            self.assertIn("GUARD_BLOCKED", guard.status_line())

    def test_moved_head_reports_stale(self):
        self._write("abc1234")
        with mock.patch.object(guard, "_head", return_value="def5678"):
            line = guard.status_line()
        self.assertIn("缓存过期", line)
        self.assertNotIn("GUARD_BLOCKED", line)      # 旧判词不许当现状印出来

    def test_headless_cache_still_reports(self):
        self._write("")
        with mock.patch.object(guard, "_head", return_value="def5678"):
            self.assertIn("GUARD_BLOCKED", guard.status_line())

    def test_partial_run_does_not_write_cache(self):
        fake = mock.Mock(returncode=0, stdout="ENTRY_OK", stderr="")
        with mock.patch.object(guard.subprocess, "run", return_value=fake):
            guard.run(only={"entry"})
        self.assertFalse((self.rep / "guard.json").exists())

    def test_full_run_writes_cache(self):
        fake = mock.Mock(returncode=0, stdout="ENTRY_OK", stderr="")
        with mock.patch.object(guard.subprocess, "run", return_value=fake), \
             mock.patch.object(guard, "_head", return_value="abc1234"):
            guard.run()
        self.assertTrue((self.rep / "guard.json").exists())


if __name__ == "__main__":
    unittest.main()
