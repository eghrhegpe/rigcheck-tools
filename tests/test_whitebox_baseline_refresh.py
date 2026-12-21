# -*- coding: utf-8 -*-
"""test_whitebox_baseline_refresh.py — 历史报告刷新与新旧判词对照的契约测试。"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.experiment import whitebox_baseline_refresh as br  # noqa: E402
from diagnostics.experiment import whitebox_challenge as wc  # noqa: E402


def _write_box(path, s=0.1):
    lines = []
    for x, y, z in wc.BOX_V:
        lines.append("v %.6f %.6f %.6f" % (x * s, y * s, z * s))
    for q in wc.BOX_F:
        lines.append("f " + " ".join(str(i) for i in q))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


class BaselineRefresh(unittest.TestCase):
    def test_compare_docs_separates_verdict_detail_and_sha_drift(self):
        old = {
            "file": "a.obj", "g1gate_rev": 5, "verdict": "BLOCKED",
            "src_sha": "deadbeef12345678",
            "checks": [
                {"code": "SELF_INTERSECT", "level": "BLOCKED", "exec": "OK", "detail": "深穿 4 处"},
                {"code": "WELD_STUCK", "level": "BLOCKED", "exec": "OK", "detail": "未焊 118"},
            ],
        }
        new = {
            "file": "a.obj", "g1gate_rev": 9, "verdict": "PASS_WITH_LIMITS",
            "src_sha": "deadbeef12345678",
            "checks": [
                {"code": "SELF_INTERSECT", "level": "PASS_WITH_LIMITS", "exec": "OK", "detail": "无 ≥20mm 真穿透"},
                {"code": "WELD_STUCK", "level": "PASS_WITH_LIMITS", "exec": "OK", "detail": "已焊"},
            ],
        }
        ent = br.compare_docs(old, new, asset_sha256="0" * 64)
        self.assertTrue(ent["verdict_changed"])
        si = ent["target_rules"]["SELF_INTERSECT"]
        self.assertTrue(si["verdict_changed"])
        self.assertTrue(si["detail_changed"])
        weld = ent["target_rules"]["WELD_STUCK"]
        self.assertTrue(weld["verdict_changed"])
        self.assertFalse(ent["sha_matches_old"])
        self.assertIn("verdict", ent["drift_reasons"])
        self.assertIn("SELF_INTERSECT", ent["drift_reasons"])
        self.assertIn("WELD_STUCK", ent["drift_reasons"])
        self.assertIn("asset_sha", ent["drift_reasons"])
        self.assertTrue(ent["drift"])

        same = br.compare_docs(old, old, asset_sha256=old["src_sha"] + "0" * 48)
        self.assertFalse(same["drift"])
        self.assertEqual(same["drift_reasons"], [])
        detail_only = json.loads(json.dumps(old))
        detail_only["checks"][0]["detail"] = "深穿 4 处（有符号口径）"
        ent2 = br.compare_docs(old, detail_only, asset_sha256=old["src_sha"] + "0" * 48)
        si2 = ent2["target_rules"]["SELF_INTERSECT"]
        self.assertFalse(si2["verdict_changed"])
        self.assertTrue(si2["detail_changed"])
        self.assertEqual(ent2["drift_reasons"], ["SELF_INTERSECT:detail"])

    def test_refresh_baseline_writes_new_tree_and_keeps_old_bytes(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            asset_root = td / "assets"
            asset_root.mkdir()
            _write_box(asset_root / "box.obj")
            sha = hashlib.sha256((asset_root / "box.obj").read_bytes()).hexdigest()
            reports = td / "reports"
            old_path = reports / "grp" / "box_g1gate.json"
            old_path.parent.mkdir(parents=True)
            old_doc = {
                "file": "box.obj", "g1gate_rev": 5, "verdict": "PASS", "rc": 0,
                "src_sha": sha[:16], "structure_required": True, "struct_accepted": [],
                "checks": [
                    {"code": "SELF_INTERSECT", "level": "PASS", "exec": "OK", "detail": "old"},
                    {"code": "WELD_STUCK", "level": "BLOCKED", "exec": "OK", "detail": "old"},
                ],
                "readouts": {"faces": 12},
            }
            old_text = json.dumps(old_doc, ensure_ascii=False)
            old_path.write_text(old_text, encoding="utf-8")
            out = td / "current"
            doc = br.refresh_baseline(reports, asset_root, out, progress=lambda *_: None)
            self.assertEqual(old_path.read_text(encoding="utf-8"), old_text)
            self.assertEqual(doc["counts"]["assets"], 1)
            self.assertEqual(doc["counts"]["refreshed"], 1)
            self.assertEqual(doc["counts"]["errors"], 0)
            self.assertFalse(doc["errors"])
            new_path = out / "grp" / "box_g1gate.json"
            self.assertTrue(new_path.exists())
            new_doc = json.loads(new_path.read_text(encoding="utf-8"))
            from tools.gate import g1gate
            self.assertEqual(new_doc["g1gate_rev"], g1gate.G1GATE_REV)
            self.assertTrue(new_doc["structure_required"])
            det = doc["detector"]
            self.assertEqual(det["g1gate_rev"], g1gate.G1GATE_REV)
            self.assertIn("tools/gate/g1gate.py", det["source_sha256"])
            self.assertIsNotNone(det["source_sha256"]["tools/gate/g1gate.py"])
            ent = doc["assets"][0]
            self.assertEqual(ent["asset_sha256"], sha)
            self.assertTrue(ent["sha_matches_old"])
            self.assertEqual(ent["old_report"], "grp/box_g1gate.json")
            md = br.to_markdown(doc)
            self.assertIn("SELF_INTERSECT", md)
            self.assertIn("逐资产对照", md)
            with self.assertRaises(ValueError):
                br.refresh_baseline(reports, asset_root, reports, progress=lambda *_: None)


if __name__ == "__main__":
    unittest.main(verbosity=2)