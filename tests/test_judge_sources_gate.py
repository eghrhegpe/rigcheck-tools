# -*- coding: utf-8 -*-
"""test_judge_sources_gate.py — bind_gate 产物 → cards（TDD）。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.weight import judge_sources as JS  # noqa: E402

FIXTURE = {
    "verdict": "FAIL",
    "g1": {"verdict": "OK"},
    "g6": {"verdict": "FAIL",
           "worst": {"cloth": {"p999": 2.534, "max": 3.099, "part": "p017"}}},
    "g6t": {"verdict": "FAIL",
            "worst": {"p999": 3.02, "abs_p999_mm": 21.2, "part": "p017"}},
    "g7": {"verdict": "SKIP", "reason": "无 hair 类件"},
    "g10": {"verdict": "WARN"},
}


class GateSource(unittest.TestCase):
    def _write(self, doc):
        tmp = tempfile.mkdtemp()
        p = Path(tmp) / "g.json"
        p.write_text(json.dumps(doc), encoding="utf-8")
        return p

    def test_maps_fail_ok_skip(self):
        cards = {c["name"]: c for c in JS.bind_gate_json(self._write(FIXTURE))()["cards"]}
        self.assertEqual(cards["G6"]["state"], "FAIL")
        self.assertEqual(cards["G1"]["state"], "PASS")
        self.assertEqual(cards["G7"]["state"], "UNKNOWN")     # SKIP 不是绿
        self.assertEqual(cards["G10"]["state"], "UNKNOWN")

    def test_why_carries_readout(self):
        cards = {c["name"]: c for c in JS.bind_gate_json(self._write(FIXTURE))()["cards"]}
        self.assertIn("p017", cards["G6"]["why"])
        self.assertIn("p999", cards["G6"]["why"])

    def test_verdict_with_qualifier_is_still_fail(self):
        doc = {"g6t": {"verdict": "FAIL CLOTH", "worst": {"p999": 3.0, "part": "p1"}}}
        cards = {c["name"]: c for c in JS.bind_gate_json(self._write(doc))()["cards"]}
        self.assertEqual(cards["G6T"]["state"], "FAIL")

    def test_top_fail_without_gate_evidence_is_not_green(self):
        doc = {"verdict": "FAIL", "g1": {"verdict": "OK"}, "g6": {"verdict": "OK"}}
        cards = JS.bind_gate_json(self._write(doc))()["cards"]
        self.assertTrue(any(c["state"] == "FAIL" for c in cards))
        self.assertEqual([c["name"] for c in cards if c["state"] == "FAIL"], ["VERDICT"])

    def test_g6r_gate_is_mapped_when_exported(self):
        doc = {"verdict": "FAIL", "g6r": {"verdict": "FAIL", "rigid_share": 12.3,
               "parts": [{"part": "p1", "verts": 12}],
               "dom_parts": [{"part": "p048", "share": 0.99, "verts": 1211}]}}
        cards = {c["name"]: c for c in JS.bind_gate_json(self._write(doc))()["cards"]}
        self.assertEqual(cards["G6R"]["state"], "FAIL")
        self.assertIn("12.3", cards["G6R"]["why"])
        self.assertIn("p048", cards["G6R"]["why"])

    def test_gate_sig_only_maps_actionable(self):
        self.assertEqual(JS.GATE_SIG["G6"], "bind.STRETCH")
        self.assertNotIn("G1", JS.GATE_SIG)     # 分件不均没有现成动作，不许硬塞

    def test_every_gate_sig_has_route(self):
        from tools.weight import repair_router as R
        sigs = R.table()["signatures"]
        for gate, sig in JS.GATE_SIG.items():
            self.assertIn(sig, sigs, "闸 %s 映射到 %s，但路由表没有这条签名" % (gate, sig))

    def test_missing_file_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                JS.bind_gate_json(Path(tmp) / "nope.json")()


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
