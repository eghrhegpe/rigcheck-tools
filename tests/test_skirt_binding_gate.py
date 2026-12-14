"""test_skirt_binding_gate.py — BindingGate v1 的四态语义 + 修复前后两份判定

钉什么：
    ① 四态不可伪装：缺数据 → UNVERIFIED，FAIL 压过 UNVERIFIED；
    ② 原始身份 FAIL 且失败项是 B06 / B08；修复身份全 PASS；
    ③ 修复后 cloth 的 thigh 质量没塌（>500），最大影响数 4；
    ④ 本件不承载阈值。
"""
import copy
import json
import sys
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "skirt"))
import skirt_binding_gate as g  # noqa: E402

ORIG = json.loads((HERE / "baselines" / "skirt_binding_gate_card2.json").read_text(encoding="utf-8"))
FIX = json.loads((HERE / "baselines" / "skirt_binding_gate_card2_fixed.json").read_text(encoding="utf-8"))


def _report(doc):
    """把 baseline 还原成 judge() 能吃的报告形状。"""
    return {
        "schema": "skirt_binding_report/1",
        "asset": doc.get("asset") or {"blend": doc.get("state", "?"), "sha256": "0" * 64},
        "objects": {"armature": "RIG-geo", "cloth": {"cloth_long": {}, "cloth_top": {}}, "missing": []},
        "bones": {"root": "SKIRT-ROOT", "root_parent": "DEF-pelvis.L",
                  "columns": [{"col": c, "layers": ["SKIRT-%d-%d" % (c, l) for l in range(3)]}
                              for c in range(8)], "missing": []},
        "groups": {"required": ["SKIRT-ROOT"], "missing": []},
        "weights": copy.deepcopy(doc["weights"]),
        "follow": {"follow_mode": "bone_follow", "follow_config_id": "7fb0f07055166269",
                   "driver_bones": ["DEF-thigh.L", "DEF-thigh.R"], "driver_present": True},
        "side_binding": copy.deepcopy(doc["side_binding"]),
    }


class Semantics(unittest.TestCase):
    def test_missing_weights_is_unverified(self):
        rep = _report(FIX)
        rep["weights"].pop("vertices_checked")
        self.assertEqual(g.judge(rep)["verdict"], "UNVERIFIED")

    def test_fail_beats_unverified(self):
        rep = _report(FIX)
        rep["weights"].pop("vertices_checked")
        rep["bones"]["missing"] = ["SKIRT-3-1"]
        self.assertEqual(g.judge(rep)["verdict"], "FAIL")

    def test_static_skips_follow_rule(self):
        rep = _report(FIX)
        rep["follow"].update({"follow_mode": "static", "follow_config_id": None})
        res = g.judge(rep)
        self.assertEqual(next(r for r in res["rules"] if r["rule"] == "B07_follow_declared")["status"],
                         "SKIP")
        self.assertEqual(res["verdict"], "PASS")

    def test_bad_schema(self):
        rep = _report(FIX)
        rep["schema"] = "x/0"
        self.assertEqual(g.judge(rep)["verdict"], "UNVERIFIED")

    def test_short_config_id_fails(self):
        rep = _report(FIX)
        rep["follow"]["follow_config_id"] = "bf-2"
        self.assertEqual(g.judge(rep)["verdict"], "FAIL")


class BeforeAfter(unittest.TestCase):
    def test_original_fails_b06_b08(self):
        self.assertEqual(ORIG["verdict"], "FAIL")
        self.assertEqual(sorted(r["rule"] for r in ORIG["rules"] if r["status"] == "FAIL"),
                         ["B06_max_influences", "B08_side_binding"])
        self.assertEqual(ORIG["weights"]["over4"], 4878)
        self.assertEqual(ORIG["weights"]["max_influences"], 6)
        self.assertEqual(sorted(ORIG["side_binding"]["mismatched"]), ["leg_L", "leg_R"])

    def test_repaired_passes_all(self):
        self.assertEqual(FIX["verdict"], "PASS")
        self.assertEqual([r["rule"] for r in FIX["rules"] if r["status"] != "PASS"], [])
        self.assertEqual(FIX["weights"]["max_influences"], 4)
        self.assertEqual(FIX["weights"]["over4"], 0)
        self.assertEqual(FIX["side_binding"]["mismatched"], [])

    def test_thigh_mass_survived(self):
        po = FIX["weights"]["per_object"]["cloth_long"]
        self.assertGreater(po["thigh_L"], 500)
        self.assertGreater(po["thigh_R"], 500)
        self.assertEqual(ORIG["weights"]["per_object"]["cloth_long"]["thigh_L"], 932.7)

    def test_legs_now_own_side(self):
        po = FIX["weights"]["per_object"]
        self.assertEqual(po["leg_L"]["dominant_thigh"], "DEF-thigh.R")   # 骨名侧≠解剖侧，几何侧一致
        self.assertEqual(po["leg_R"]["dominant_thigh"], "DEF-thigh.L")
        self.assertTrue(po["leg_L"]["side_ok"] and po["leg_R"]["side_ok"])

    def test_no_threshold_fields(self):
        for doc in (ORIG, FIX):
            self.assertNotIn("threshold", json.dumps({k: doc[k] for k in ("rules", "weights")}).lower())
