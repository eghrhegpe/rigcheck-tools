# -*- coding: utf-8 -*-
"""test_manifest_repair_notes.py — manifest --repair-notes 的回归（2026-12-16）。

钉住四件事：
1. checks.<x>_note 的字符串值包成 {"note": ...}，其余 checks 不动；
2. 修完 manifest --check 为 0 错；
3. 不是 *_note 的字符串仍然拒绝，且文件不落盘；
4. 不能和 --ref-view / 重建参数混用；重复跑幂等。

跑法：python test_manifest_repair_notes.py
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
MANIFEST = HERE / "tools/asset/manifest.py"


class _Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.p = Path(self._td.name) / "asset.json"

    def tearDown(self):
        self._td.cleanup()

    BASE = {"asset": "ch_x", "kind": "character", "source": "", "generated": "",
            "files": {}, "bind": "na", "known_limits": [], "geometry": {}, "rig": {},
            "checks": {}, "refs": {}, "status": "PASS"}

    def write(self, doc):
        full = {**self.BASE, **doc}
        self.p.write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")

    def run_manifest(self, *extra):
        return subprocess.run(
            [sys.executable, str(MANIFEST), "--asset", "ch_x", "--out", str(self.p), *extra],
            capture_output=True, text=True, timeout=60)


class TestRepairNotes(_Base):
    def test_wraps_note_strings_and_keeps_other_checks(self):
        self.write({"asset": "ch_x", "refs": {}, "checks": {
            "a_note": "说明文字", "keep": {"note": "原样"}, "other": {"note": "别的段落"}}})
        r = self.run_manifest("--repair-notes")
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        d = json.loads(self.p.read_text(encoding="utf-8"))
        self.assertEqual(d["checks"]["a_note"], {"note": "说明文字"})
        self.assertEqual(d["checks"]["keep"], {"note": "原样"})
        self.assertEqual(d["checks"]["other"], {"note": "别的段落"})
        c = subprocess.run([sys.executable, str(MANIFEST), "--check", str(self.p)],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(c.returncode, 0, c.stdout + c.stderr)
        self.assertIn("0 错", c.stdout)

    def test_non_note_string_still_refused_and_file_untouched(self):
        doc = {"asset": "ch_x", "refs": {}, "checks": {"a_note": "x", "bad": "str"}}
        self.write(doc)
        before = self.p.read_bytes()
        r = self.run_manifest("--repair-notes")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.p.read_bytes(), before)

    def test_conflict_with_ref_view_refused(self):
        self.write({"asset": "ch_x", "refs": {}, "checks": {"a_note": "x"}})
        before = self.p.read_bytes()
        r = self.run_manifest("--repair-notes", "--ref-view", "休闲裙.character_art=a/b.png")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.p.read_bytes(), before)

    def test_idempotent(self):
        self.write({"asset": "ch_x", "refs": {}, "checks": {"a_note": "x"}})
        r1 = self.run_manifest("--repair-notes")
        self.assertEqual(r1.returncode, 0, r1.stderr + r1.stdout)
        once = self.p.read_text(encoding="utf-8")
        r2 = self.run_manifest("--repair-notes")
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertEqual(self.p.read_text(encoding="utf-8"), once)


if __name__ == "__main__":
    unittest.main(verbosity=2)