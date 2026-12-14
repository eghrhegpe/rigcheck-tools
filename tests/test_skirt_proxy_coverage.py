"""第十一轮：ProxyCoverageEvaluator 的负向测试。

重点是两类假绿：
  ① 没有代理几何却报 Recall=1.0（分母被悄悄换成「代理点数」）；
  ② 腰臀真值被肢体胶囊"覆盖"（拿腿的胶囊去顶替臀部覆盖，上一轮 C 图已证伪的思路）。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_proxy_coverage as PC  # noqa: E402

TOPO = "f3616e21144478e5"


def truth(points, topo=TOPO):
    return {"schema": PC.TRUTH_SCHEMA, "frame": 40, "threshold_mm": 10.0,
            "sampling": {"rule": "x", "topology": topo},
            "points": [{"sample_id": "%s|%s|v:%d|r:%s" % (m, topo, i, r),
                        "mesh": m, "topology": topo, "vertex_id": i, "region": r,
                        "world_position": p, "depth_mm": d, "validity": "VALID"}
                       for (m, i, r, p, d) in points]}


def spec(proxies=(), absent=()):
    return {"schema": PC.SPEC_SCHEMA, "proxies": list(proxies), "absent": list(absent)}


CAP_LEG = {"id": "thigh_leg_L", "type": "capsule", "provenance": "test", "approx": True,
           "a": [-0.031, 0.0, -0.05], "b": [-0.031, 0.0, -0.45], "radius_m": 0.06, "tol_mm": 0.0}


class NoProxyNoPerfectRecall(unittest.TestCase):
    def test_empty_proxy_set_is_rejected(self):
        with self.assertRaises(ValueError) as c:
            PC.evaluate(truth([("cloth_long", 1, "thigh", [0, 0, 0], 20.0)]), spec())
        self.assertIn("EMPTY_PROXY_SET", str(c.exception))

    def test_absent_proxy_reports_unqueryable_not_hit(self):
        doc = PC.evaluate(truth([("cloth_long", 1, "waist", [0, 0, 0], 20.0)]),
                          spec(absent=[{"id": "pelvis_glute", "reason": "GEOMETRY_ABSENT_IN_ASSET"}]))
        row = doc["matrix"]["waist"]["pelvis_glute"]
        self.assertEqual(row[PC.UNQUERYABLE], 1)
        self.assertEqual(row[PC.HIT], 0)
        self.assertIsNone(doc["recall_by_region"]["waist"]["pelvis_glute"])   # 不是 1.0

    def test_precision_is_none_without_negatives(self):
        doc = PC.evaluate(truth([("cloth_long", 1, "thigh", [-0.031, 0, -0.2], 20.0)]), spec([CAP_LEG]))
        self.assertIsNone(doc["precision"])
        self.assertIn("负样本", doc["precision_why"])


class LimbCapsuleCannotClaimWaist(unittest.TestCase):
    def test_waist_truth_not_covered_by_limb_capsules(self):
        # 腰臀点在高处（z=0.15），腿胶囊在 z<0 —— 不得判 HIT
        doc = PC.evaluate(truth([("cloth_long", 7, "waist", [-0.02, 0.03, 0.15], 30.0)]), spec([CAP_LEG]))
        self.assertEqual(doc["matrix"]["waist"]["thigh_leg_L"][PC.MISS], 1)
        self.assertEqual(doc["recall_by_region"]["waist"]["thigh_leg_L"], 0.0)

    def test_thigh_point_inside_capsule_is_hit(self):
        doc = PC.evaluate(truth([("cloth_long", 8, "thigh", [-0.05, 0.0, -0.2], 30.0)]), spec([CAP_LEG]))
        self.assertEqual(doc["matrix"]["thigh"]["thigh_leg_L"][PC.HIT], 1)
        self.assertEqual(doc["recall_by_region"]["thigh"]["thigh_leg_L"], 1.0)


class CapsuleMath(unittest.TestCase):
    def test_distance_to_segment_clamps_to_endpoint(self):
        d = PC.point_segment_distance_mm((0, 0, 0), (0, 0, 0.1), (0, 0, 0.2))
        self.assertAlmostEqual(d, 100.0)      # 落在 a 端点外，最近点是 a

    def test_zero_length_segment(self):
        d = PC.point_segment_distance_mm((0.03, 0, 0), (0, 0, 0), (0, 0, 0))
        self.assertAlmostEqual(d, 30.0)

    def test_boundary_uses_tol(self):
        cap = dict(CAP_LEG, radius_m=0.05, tol_mm=2.0)
        cls, _d, signed = PC.capsule_query((-0.031 + 0.0515, 0.0, -0.2), cap)   # 51.5mm 半径差
        self.assertEqual(cls, PC.HIT)                                            # signed=1.5 ≤ 2
        self.assertAlmostEqual(signed, 1.5, places=1)


class IdentityDiscipline(unittest.TestCase):
    def test_sample_identity_drift_raises(self):
        t = truth([("cloth_long", 1, "thigh", [0, 0, 0], 20.0)], topo=TOPO)
        t["points"][0]["topology"] = "0000000000000000"
        with self.assertRaises(ValueError) as c:
            PC.evaluate(t, spec([CAP_LEG]))
        self.assertIn("SAMPLE_IDENTITY_DRIFT", str(c.exception))

    def test_spec_requires_provenance_and_radius(self):
        bad = dict(CAP_LEG)
        bad.pop("provenance")
        with self.assertRaises(ValueError) as c:
            PC.evaluate(truth([("cloth_long", 1, "thigh", [0, 0, 0], 20.0)]), spec([bad]))
        self.assertIn("PROXY_MISSING_FIELD", str(c.exception))
        bad2 = dict(CAP_LEG, radius_m=0.0)
        with self.assertRaises(ValueError) as c:
            PC.evaluate(truth([("cloth_long", 1, "thigh", [0, 0, 0], 20.0)]), spec([bad2]))
        self.assertIn("CAPSULE_BAD_RADIUS", str(c.exception))


if __name__ == "__main__":
    unittest.main()