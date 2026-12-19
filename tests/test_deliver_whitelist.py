# -*- coding: utf-8 -*-
"""test_deliver_whitelist.py — 老件重交付白名单的四档分类

每条用例都是为了钉住一个「凭直觉会判错」的边界：
GLB 缺失 ≠ 可重拆；blend 件数够 ≠ 可重导（105 件未绑碎件照样不过闸）。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from deliver import deliver_whitelist as W  # noqa: E402

OK_GLB = {"ok": True, "verdict": "SPLIT_PASS", "stats": {"parts": 58}, "codes": []}
FAIL_GLB = {"ok": False, "verdict": "SPLIT_FAIL_REGEN", "stats": {"parts": 1},
            "codes": [{"code": "G1", "level": "ERROR", "msg": "件数 1 < 8"}]}


class Tiers(unittest.TestCase):
    def test_glb_pass_is_redeliver(self):
        self.assertEqual(W.classify(OK_GLB, blend_ok=True, blend={"parts": 58, "ok": True})[0],
                         "REDELIVER_OK")

    def test_missing_glb_is_historical(self):
        self.assertEqual(W.classify(None, blend_ok=True, blend={"parts": 58, "ok": True})[0],
                         "HISTORICAL")

    def test_monolith_blend_is_regen(self):
        self.assertEqual(W.classify(FAIL_GLB, blend_ok=True,
                                    blend={"parts": 1, "ok": False, "verdict": "SPLIT_FAIL_REGEN"})[0],
                         "REGEN_NEEDED")

    def test_many_parts_but_gate_fail_is_rework(self):
        """105 件 tripo_part 碎件、G5 全红：件数够不等于能重导。"""
        blend = {"parts": 105, "ok": False, "verdict": "SPLIT_FAIL",
                 "codes": [{"code": "G5", "level": "ERROR", "msg": "103/104 件无绑定"}]}
        level, why = W.classify(FAIL_GLB, blend_ok=True, blend=blend)
        self.assertEqual(level, "REWORK_NEEDED")
        self.assertIn("无绑定", why)

    def test_split_blend_is_resplit(self):
        self.assertEqual(W.classify(FAIL_GLB, blend_ok=True, blend={"parts": 58, "ok": True})[0],
                         "RESPLIT_NEEDED")

    def test_no_blend_file(self):
        self.assertEqual(W.classify(FAIL_GLB, blend_ok=False, blend=None)[0], "HISTORICAL")

    def test_unprobed_blend_is_rework(self):
        self.assertEqual(W.classify(FAIL_GLB, blend_ok=True, blend=None)[0], "REWORK_NEEDED")


class MarkLedger(unittest.TestCase):
    def test_mark_writes_ledger(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "dist"
            d = root / "某件"
            d.mkdir(parents=True)
            (d / "asset.json").write_text('{"asset": "x", "files": {}}', encoding="utf-8")
            led = Path(td) / "hist.json"
            W.main(["--root", str(root), "--no-blend-probe", "--mark", str(led)])
            data = json.loads(led.read_text(encoding="utf-8"))
            self.assertEqual(len(data["rows"]), 1)
            self.assertEqual(data["rows"][0]["dir"], "某件")


class ScanShape(unittest.TestCase):
    def test_real_dist_rows(self):
        """真实仓（12 件）只验形状与不变量：每行必须有合法档位，且件数与档位互不矛盾。"""
        root = HERE.parent / "rigcheck-dist"
        if not root.exists():
            self.skipTest("无 rigcheck-dist")
        rows = W.scan(root, blend_probe=False)
        if not rows:
            self.skipTest("rigcheck-dist 无 asset.json")
        for r in rows:
            self.assertIn(r["level"], {"REDELIVER_OK", "RESPLIT_NEEDED", "REWORK_NEEDED", "HISTORICAL"})
            if r["level"] == "REDELIVER_OK":
                self.assertIsNotNone(r["parts"])
            if r["level"] == "HISTORICAL":
                self.assertTrue(r["parts"] is None or not r["blend_ok"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
