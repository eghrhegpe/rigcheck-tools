"""第十三轮 P0：姿态身份修正的硬约束（不一致必须拒绝，不许近似匹配）。"""
import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_proxy_remeasure as R  # noqa: E402

BASE = Path("/home/user/dev/AI-3d-model-library/_rigcheck/baselines")


def load(name):
    return json.loads((BASE / name).read_text(encoding="utf-8"))


class PoseIdentity(unittest.TestCase):
    def setUp(self):
        self.truth = load("skirt_ground_truth_card2_flex50L_f30.json")
        self.posed = load("skirt_proxy_spec_card2_v3_posed_f30.json")
        self.rest = load("skirt_proxy_spec_card2_v3.json")

    def test_pose_match_passes(self):
        pb = R._check_pose(self.truth, self.posed)
        self.assertEqual(pb["frame"], self.truth["frame"])

    def test_frame_mismatch_rejected(self):
        bad = copy.deepcopy(self.posed)
        bad["pose_binding"]["frame"] = 31
        with self.assertRaises(ValueError) as cm:
            R._check_pose(self.truth, bad)
        self.assertIn("POSE_IDENTITY_MISMATCH", str(cm.exception))

    def test_axis_mismatch_rejected(self):
        bad = copy.deepcopy(self.posed)
        bad["pose_binding"]["axis"] = "world_y"
        with self.assertRaises(ValueError):
            R._check_pose(self.truth, bad)

    def test_angle_mismatch_rejected(self):
        bad = copy.deepcopy(self.posed)
        bad["pose_binding"]["angle_deg"] += 0.5
        with self.assertRaises(ValueError):
            R._check_pose(self.truth, bad)

    def test_missing_pose_binding_rejected(self):
        bad = copy.deepcopy(self.posed)
        bad.pop("pose_binding")
        with self.assertRaises(ValueError) as cm:
            R._check_pose(self.truth, bad)
        self.assertIn("POSE_IDENTITY_MISSING", str(cm.exception))

    def test_radius_frozen(self):
        self.assertEqual(len(set(R._check_radius(self.rest, self.posed).values())), 4)
        bad = copy.deepcopy(self.posed)
        bad["proxies"][0]["radius_m"] += 0.001
        with self.assertRaises(ValueError) as cm:
            R._check_radius(self.rest, bad)
        self.assertIn("RADIUS_CHANGED", str(cm.exception))

    def test_endpoints_actually_moved_and_radius_kept(self):
        pb = self.posed["pose_binding"]
        self.assertEqual(pb["endpoint_source"], "EVALUATED_POSE_BONE_HEAD_TAIL_IN_WORLD")
        moved = {c["id"]: c["pose_endpoint_shift_mm"]["b"] for c in self.posed["proxies"]}
        self.assertGreater(moved["thigh_leg_R"], 100.0)   # 右腿确实弯了
        self.assertEqual(moved["thigh_leg_L"], 0.0)       # 未驱动腿不动
        for c in self.posed["proxies"]:
            self.assertEqual(c["radius_m"], next(r["radius_m"] for r in self.rest["proxies"]
                                                 if r["id"] == c["id"]))


class ScopedPrecision(unittest.TestCase):
    def test_waist_not_in_limb_denominator(self):
        cov = json.loads((BASE / "skirt_proxy_coverage_card2_flex50L_f30_posed.json").read_text())
        neg = load("skirt_negative_set_card2_flex50L_f30.json")
        caps = [c for c in load("skirt_proxy_spec_card2_v3_posed_f30.json")["proxies"]
                if c["id"] == "thigh_leg_R"]
        out = R.scoped_precision(cov["posed"], neg, caps)["thigh_leg_R"]
        self.assertEqual(out["scope_regions"], ["hip", "thigh"])
        self.assertGreater(out["waist_hits_outside_scope"], 0)
        self.assertNotEqual(out["negatives_in_scope"], 26847)   # 不是混合分母

    def test_no_negative_in_scope_gives_none(self):
        cov = {"matrix": {"knee": {"shin_leg_R": {"HIT": 0, "MISS": 5, "UNQUERYABLE": 0}}}}
        neg = {"points": [{"region": "waist", "world_position": [0, 0, 0], "validity": "VALID"}]}
        cap = [c for c in load("skirt_proxy_spec_card2_v3_posed_f30.json")["proxies"]
               if c["id"] == "shin_leg_R"]
        out = R.scoped_precision(cov, neg, cap)["shin_leg_R"]
        self.assertIsNone(out["precision_scoped"])
        self.assertEqual(out["precision_status"], "NO_NEGATIVE_IN_SCOPE")


if __name__ == "__main__":
    unittest.main()
