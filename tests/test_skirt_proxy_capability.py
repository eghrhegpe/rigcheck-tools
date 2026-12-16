"""ProxyCapabilityStudy P0：网格代理评估口径 + 冻结真值 + 协议常量。"""
import json
import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_mesh_proxy_eval as E  # noqa: E402
import skirt_truth_protocol as P  # noqa: E402
import skirt_truth_tags as T  # noqa: E402

BASE = ROOT / "baselines"
RESEARCH = ROOT / "research"


class MeshDistance(unittest.TestCase):
    def test_point_above_triangle_center(self):
        P = np.array([[3.0, 3.0, 5.0]])
        A, B, C = np.array([[0., 0., 0.]]), np.array([[10., 0., 0.]]), np.array([[0., 10., 0.]])
        d = E.point_triangle_distance(P, A, B, C)
        self.assertAlmostEqual(float(d[0, 0]), 5.0, places=6)

    def test_point_outside_triangle_uses_edge(self):
        P = np.array([[20.0, 20.0, 0.0]])
        A, B, C = np.array([[0., 0., 0.]]), np.array([[10., 0., 0.]]), np.array([[0., 10., 0.]])
        d = E.point_triangle_distance(P, A, B, C)
        self.assertAlmostEqual(float(d[0, 0]), 21.2132034356, places=4)


class FrozenTruth(unittest.TestCase):
    def setUp(self):
        self.frozen = json.loads((BASE / "skirt_truth_classification_frozen_knee_v1.json")
                                .read_text(encoding="utf-8"))
        self.audit = json.loads((BASE / "skirt_truth_semantics_knee_card2_flex50L_f30.json")
                               .read_text(encoding="utf-8"))

    def test_counts_frozen(self):
        self.assertEqual(self.frozen["status"], "FROZEN")
        c = self.frozen["counts"]
        self.assertEqual((c["points"], c["surface_crossing"], c["deep_interior"], c["both"],
                          c["unclassified"]), (5, 5, 5, 5, 0))

    def test_original_identity_untouched(self):
        a = {p["sample_id"]: p for p in self.audit["points"]}
        for p in self.frozen["points"]:
            self.assertIn(p["sample_id"], a)
            self.assertEqual(p["world_position"], a[p["sample_id"]]["world_position"])
            self.assertEqual(p["inside_depth_mm"], a[p["sample_id"]]["inside_depth_mm"])

    def test_revision_present(self):
        self.assertEqual(len(self.frozen["revision"]), 16)


class ProtocolConstants(unittest.TestCase):
    def test_protocol_frozen_and_constants(self):
        doc = P.load()
        self.assertEqual(doc["status"], "FROZEN")
        self.assertEqual(doc["deep_interior"]["deep_mm"], 30.0)
        self.assertEqual(doc["surface_crossing"]["minimum_edges"], 1)
        self.assertTrue(doc["deep_interior"]["not_fitted_from_distribution"])

    def test_labels_not_mutually_derivable(self):
        a = T.classify({"inside_depth_mm": 85.0, "crossing_edges": None})
        self.assertIsNone(a["surface_crossing"])      # 深埋不推导表面穿越
        self.assertTrue(a["deep_interior"])
        b = T.classify({"inside_depth_mm": None, "crossing_edges": 5})
        self.assertIsNone(b["deep_interior"])         # 表面穿越不推导深埋
        self.assertTrue(b["surface_crossing"])

    def test_deep_mm_comes_from_protocol_not_literal(self):
        self.assertEqual(T.DEEP_MM, P.deep_mm())


class CandidateEval(unittest.TestCase):
    def setUp(self):
        self.doc = json.loads((RESEARCH / "skirt_mesh_proxy_eval_card2_flex50L_f30.json")
                             .read_text(encoding="utf-8"))

    def test_both_candidates_report_zero_knee_hits(self):
        for name, r in self.doc["candidates"].items():
            self.assertEqual(r["knee_points"], 5, name)
            self.assertEqual(r["knee_hits"], 0, name)
            self.assertEqual(len(r["per_point"]), 5, name)

    def test_deep_recall_never_numeric(self):
        for r in self.doc["candidates"].values():
            self.assertEqual(r["deep_recall"], "UNSUPPORTED_CAPABILITY")

    def test_regions_reported_separately(self):
        for r in self.doc["candidates"].values():
            for region in ("waist", "thigh", "knee", "hip"):
                self.assertIn(region, r["false_positive_by_region"])

    def test_tol_declared_and_no_production(self):
        self.assertEqual(self.doc["tol_mm"], 10.0)
        self.assertTrue(self.doc["tol_declared_not_fitted"])
        self.assertEqual(self.doc["production_integration"], "NOT_APPROVED")

    def test_open_patch_declares_no_volume_capability(self):
        cand = json.loads((RESEARCH / "skirt_mesh_proxy_candidates_card2_flex50L_f30.json")
                         .read_text(encoding="utf-8"))
        for c in cand["candidates"].values():
            self.assertFalse(c["closed"])
            self.assertEqual(c["declared_capability"], "MESH_SURFACE_PROXIMITY")
            self.assertEqual(len(c["geometry_digest"]), 16)
            self.assertEqual(len(c["topology_digest"]), 16)


if __name__ == "__main__":
    unittest.main()
