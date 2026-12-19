# -*- coding: utf-8 -*-
"""test_deliver_shots_audit.py — 交付现状图体检的四档判词

PASS：图文账三方一致；FAIL：缺账/缺图/图被改/血缘不符；WARN：渲染失败有账无图、
老件未冻结 checks.shots（属预期，不该判红）。
"""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from deliver import deliver_shots_audit as A  # noqa: E402


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _build(td: Path, *, ok=True, tamper=False, asset=True, frozen=True, ledger=True,
           card_sha8=None):
    d = td / "件" / "体检图" / "交付现状"
    d.mkdir(parents=True, exist_ok=True)
    contact = d / "contact_sheet.png"
    contact.write_bytes(b"png-bytes")
    sha = _sha(contact)
    if ledger:
        (d / "deliver_shots.json").write_text(json.dumps({
            "ok": ok, "dir": str(d), "contact": str(contact),
            "contact_sha256": "0" * 64 if tamper else sha,
            "source_sha256": "glb-abc", "epoch": "e3", "size": 512,
            "sidecar": True, "views": ["a", "b"], "error": None if ok else "rc=1",
        }), encoding="utf-8")
    if card_sha8 is not None:
        (d / "contact_index.json").write_text(json.dumps({
            "info": {"meta_parts": {"sha8": card_sha8, "asset": "件", "tool": "shot_turnaround"}
        }}), encoding="utf-8")
    if asset:
        (td / "件" / "asset.json").write_text(json.dumps({
            "asset": "件", "files": {"glb_sha": "glb-abc"},
            "checks": {"shots": {"contact_sha256": sha}} if frozen else {},
        }), encoding="utf-8")
    return d


class Levels(unittest.TestCase):
    def test_pass(self):
        with tempfile.TemporaryDirectory() as td:
            d = _build(Path(td))
            self.assertEqual(A.check_dir(d)["level"], "PASS")

    def test_tampered_contact(self):
        with tempfile.TemporaryDirectory() as td:
            d = _build(Path(td), tamper=True)
            self.assertEqual(A.check_dir(d)["level"], "FAIL")

    def test_missing_ledger(self):
        with tempfile.TemporaryDirectory() as td:
            d = _build(Path(td), ledger=False)
            self.assertEqual(A.check_dir(d)["level"], "FAIL")

    def test_render_failed_is_warn(self):
        with tempfile.TemporaryDirectory() as td:
            d = _build(Path(td), ok=False)
            r = A.check_dir(d)
            self.assertEqual(r["level"], "WARN")
            self.assertTrue(any("失败" in n for n in r["notes"]))

    def test_old_asset_not_frozen_is_warn(self):
        with tempfile.TemporaryDirectory() as td:
            d = _build(Path(td), frozen=False)
            r = A.check_dir(d)
            self.assertEqual(r["level"], "WARN")
            self.assertTrue(any("未冻结" in n for n in r["notes"]))

    def test_card_sha_matches_glb_sha_is_pass(self):
        with tempfile.TemporaryDirectory() as td:
            d = _build(Path(td), card_sha8="glb-abc")
            row = A.check_dir(d)
            self.assertEqual(row["level"], "PASS")
            self.assertEqual(row["card_sha8"], "glb-abc")

    def test_card_sha_mismatch_is_fail(self):
        with tempfile.TemporaryDirectory() as td:
            d = _build(Path(td), card_sha8="deadbeef")
            row = A.check_dir(d)
            self.assertEqual(row["level"], "FAIL")
            self.assertIn("图与件不是同一版", "".join(row["notes"]))

    def test_source_sha_mismatch_is_fail(self):
        with tempfile.TemporaryDirectory() as td:
            d = _build(Path(td), asset=False)
            (Path(td) / "件" / "asset.json").write_text(json.dumps({
                "files": {"glb_sha": "另一版"}, "checks": {}}), encoding="utf-8")
            self.assertEqual(A.check_dir(d)["level"], "FAIL")

    def test_uncovered_counts_denominator(self):
        with tempfile.TemporaryDirectory() as td:
            _build(Path(td))
            bare = Path(td) / "裸件"
            bare.mkdir()
            (bare / "asset.json").write_text('{"files": {}}', encoding="utf-8")
            self.assertEqual(len(A.uncovered(Path(td))), 1)
            self.assertIn("裸件", A.uncovered(Path(td))[0])

    def test_historical_marks_leave_denominator(self):
        """标历史件不再算「待补」：分母从「缺 N」变成「标历史 N」。"""
        with tempfile.TemporaryDirectory() as td:
            bare = Path(td) / "历史件"
            bare.mkdir()
            (bare / "asset.json").write_text('{"files": {}}', encoding="utf-8")
            self.assertEqual(len(A.uncovered(Path(td))), 1)
            led = Path(td) / "led.json"
            led.write_text(json.dumps({"rows": [{"dir": "历史件", "level": "REGEN_NEEDED",
                                                "why": "源 blend 也是整模"}]}), encoding="utf-8")
            hist = A.load_historical(led)
            self.assertEqual(len(A.uncovered(Path(td), hist)), 0)
            self.assertIn("历史件", hist)

    def test_scan_counts(self):
        with tempfile.TemporaryDirectory() as td:
            _build(Path(td))
            self.assertEqual(len(A.scan(Path(td))), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
