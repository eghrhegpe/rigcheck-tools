"""test_skirt_binding_gate.py — BindingGate v1 的四态语义与 card2 判定

钉什么：
    ① 四态不可伪装：缺数据 → UNVERIFIED，绝不当 PASS；FAIL 压过 UNVERIFIED；
    ② card2 实测判定 = FAIL，且失败项是 B06（5–6 影响）与 B08（跨侧驱动）；
    ③ 本件不承载阈值：报告与判决里都不许出现 mm 判据字段。
"""
import json
import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "skirt"))
import skirt_binding_gate as g  # noqa: E402

DOC = json.loads((HERE / "baselines" / "skirt_binding_gate_card2.json").read_text(encoding="utf-8"))
REP = DOC["report"]


def _good():
    rep = json.loads(json.dumps(REP))
    rep["weights"].update({"over4": 0, "max_influences": 4})
    for k in rep["weights"]["per_object"]:
        rep["weights"]["per_object"][k]["over4"] = 0
        rep["weights"]["per_object"][k]["max_influences"] = 4
    rep["side_binding"]["mismatched"] = []
    for k in rep["side_binding"]["meshes"]:
        rep["side_binding"]["meshes"][k]["side_ok"] = True
    return rep


class Semantics(unittest.TestCase):
    def test_good_report_passes(self):
        self.assertEqual(g.judge(_good())["verdict"], "PASS")

    def test_missing_weights_is_unverified_not_pass(self):
        rep = _good()
        rep["weights"].pop("vertices_checked")
        self.assertEqual(g.judge(rep)["verdict"], "UNVERIFIED")

    def test_fail_beats_unverified(self):
        rep = _good()
        rep["weights"].pop("vertices_checked")
        rep["bones"]["missing"] = ["SKIRT-3-1"]
        self.assertEqual(g.judge(rep)["verdict"], "FAIL")

    def test_static_skips_follow_rule(self):
        rep = _good()
        rep["follow"].update({"follow_mode": "static", "follow_config_id": None})
        res = g.judge(rep)
        b07 = next(r for r in res["rules"] if r["rule"] == "B07_follow_declared")
        self.assertEqual(b07["status"], "SKIP")
        self.assertEqual(res["verdict"], "PASS")

    def test_bad_schema(self):
        rep = _good()
        rep["schema"] = "something/0"
        self.assertEqual(g.judge(rep)["verdict"], "UNVERIFIED")

    def test_short_config_id_fails(self):
        rep = _good()
        rep["follow"]["follow_config_id"] = "bf-2"
        self.assertEqual(g.judge(rep)["verdict"], "FAIL")


class Card2(unittest.TestCase):
    def test_verdict_is_fail(self):
        self.assertEqual(DOC["verdict"], "FAIL")

    def test_failing_rules_are_b06_b08(self):
        bad = sorted(r["rule"] for r in DOC["rules"] if r["status"] == "FAIL")
        self.assertEqual(bad, ["B06_max_influences", "B08_side_binding"])

    def test_over4_is_on_cloth_long(self):
        po = REP["weights"]["per_object"]
        self.assertEqual(REP["weights"]["over4"], 4878)
        self.assertEqual(REP["weights"]["max_influences"], 6)
        self.assertEqual({k: v["over4"] for k, v in po.items() if v["over4"]},
                         {"cloth_long": 4878})

    def test_side_binding_mismatch_is_both_legs(self):
        self.assertEqual(sorted(DOC["report"]["side_binding"]["mismatched"]), ["leg_L", "leg_R"])
        self.assertLess(DOC["report"]["side_binding"]["bone_head_x"]["DEF-thigh.R"], 0)
        self.assertGreater(DOC["report"]["side_binding"]["meshes"]["leg_R"]["centroid_x"], 0)

    def test_no_threshold_fields(self):
        for r in DOC["rules"]:
            self.assertNotIn("threshold", json.dumps(r).lower())
