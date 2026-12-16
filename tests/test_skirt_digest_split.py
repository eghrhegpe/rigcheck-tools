"""第十三轮：measurement_digest 与 identity_digest 不许互相顶替。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_follow_experiment as E  # noqa: E402


def exp(ident, peak=1.0):
    return {"assets": [{"asset_id": "a", "identity": ident, "cells": [
        {"motion_family": "hip_flexion", "pose_class": "mild", "direction": "left",
         "modes": {"static": {"peak_mm": peak, "points_at_peak": 1, "protocol_id": "p1", "identity": ident},
                   "bone_follow": {"peak_mm": peak, "points_at_peak": 1, "protocol_id": "p2", "identity": ident}}}]}]}


class DigestSplit(unittest.TestCase):
    def test_identity_only_change_keeps_measurement(self):
        a = E._repro_digest(exp({"skeleton": "x"}))
        b = E._repro_digest(exp({"skeleton": "x", "anatomical_side": "RIGHT"}))
        self.assertEqual(a["measurement_digest"], b["measurement_digest"])
        self.assertNotEqual(a["identity_digest"], b["identity_digest"])

    def test_value_change_changes_measurement(self):
        a = E._repro_digest(exp({"s": 1}, peak=1.0))
        b = E._repro_digest(exp({"s": 1}, peak=2.0))
        self.assertNotEqual(a["measurement_digest"], b["measurement_digest"])
        self.assertEqual(a["identity_digest"], b["identity_digest"])

    def test_no_single_digest_key(self):
        d = E._repro_digest(exp({"s": 1}))
        self.assertNotIn("digest", d)         # 不许留一个「什么都证」的旧键
        self.assertIn("measurement_digest", d)
        self.assertIn("identity_digest", d)


if __name__ == "__main__":
    unittest.main()
