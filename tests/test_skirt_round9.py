"""test_skirt_round9.py — 可逆性 / 三项 thigh 指标 / 三身份

钉什么：
    ① 可逆审计：mismatch=0 且正向改动 > 0（否则「可逆」是假通过）；
    ② 侧别四态：中线骨被排除在交换之外，包裹件 SKIP 带原因码；
    ③ thigh 指标拆分后 raw 保留率 ≤100%，103.2% 由归一化增量解释；
    ④ 三身份：骨架/几何相同、权重不同；lock 里 binding_revision 与修复件一致。
"""
import json
from pathlib import Path
import unittest

HERE = Path(__file__).resolve().parent.parent
B = HERE / "baselines"


def load(name):
    return json.loads((B / name).read_text(encoding="utf-8"))


SIDE = load("skirt_side_fix_card2_v2.json")
TRIM = load("skirt_weight_trim_card2_v2.json")
IDENT = load("skirt_binding_identity.json")
LOCK = load("skirt_identity_lock_v3.json")


class Reversibility(unittest.TestCase):
    def test_zero_mismatch_but_forward_changed(self):
        r = SIDE["reversibility"]
        self.assertEqual(r["mismatch_count"], 0)
        self.assertEqual(r["max_abs_diff"], 0.0)
        self.assertGreater(r["forward_changed_entries"], 10000)
        self.assertTrue(r["pass"])

    def test_entries_cover_all_vertices(self):
        self.assertEqual(SIDE["reversibility"]["entries_compared"], 48873)


class SideClasses(unittest.TestCase):
    def test_four_classes(self):
        self.assertEqual(SIDE["side_classes"], ["left", "right", "midline", "unknown"])

    def test_midline_excluded(self):
        self.assertIn("DEF-pelvis.L", SIDE["midline_excluded"])
        self.assertIn("DEF-shoulder.R", SIDE["midline_excluded"])

    def test_cross_residual_zero_on_limbs(self):
        after = SIDE["cross_side_residual_after"]
        for m in ("leg_L", "leg_R", "arm_L", "arm_R", "hand_L", "hand_R", "foot_L", "foot_R"):
            self.assertLess(after[m], 1e-6, m)

    def test_garment_skip_has_reason_code(self):
        skips = SIDE["garment_or_midline_skips"]
        codes = {s["mesh"]: s["skip_reason"] for s in skips}
        self.assertEqual(codes.get("cloth_long"), "WRAPPED_GARMENT_MULTI_SIDE_DRIVE")

    def test_isolation_and_status(self):
        iso = SIDE["single_bone_isolation"]
        self.assertLess(iso["DEF-thigh.R"]["idle_mm"], 0.5)
        self.assertLess(iso["DEF-thigh.L"]["idle_mm"], 0.5)
        self.assertEqual(SIDE["status"], "PASS")


class TrimMetrics(unittest.TestCase):
    def test_raw_retention_never_exceeds_one(self):
        for pol in ("naive", "protect_thigh"):
            st = TRIM["policies"][pol]["stats"]["cloth_long"]
            self.assertLessEqual(st["thigh_mass_retention_raw"], 1.0001, pol)

    def test_103_percent_is_normalization_not_retention(self):
        st = TRIM["policies"]["protect_thigh"]["stats"]["cloth_long"]
        self.assertAlmostEqual(st["thigh_mass_retention_raw"], 1.0, places=3)
        self.assertGreater(st["thigh_mass_delta_normalized"], 0)
        ratio = st["thigh_weight_normalized_after"] / st["thigh_weight_raw_before"]
        self.assertAlmostEqual(ratio, 1.032, places=3)
        self.assertIn("归一化", TRIM["answer"])

    def test_naive_loses_raw_mass(self):
        st = TRIM["policies"]["naive"]["stats"]["cloth_long"]
        self.assertLess(st["thigh_mass_retention_raw"], 0.95)
        self.assertLess(st["thigh_mass_delta_normalized"], 10.0)


class Identity(unittest.TestCase):
    def test_three_identities(self):
        c = IDENT["comparison"]
        self.assertIn("SAME", c["skeleton"])
        self.assertIn("SAME", c["geometry"])
        self.assertIn("CHANGED", c["weight"])

    def test_lock_matches_repaired(self):
        rep = IDENT["repaired"]
        self.assertEqual(LOCK["skeleton_identity"], rep["skeleton"]["identity"])
        self.assertEqual(LOCK["geometry_identity"], rep["geometry"]["identity"])
        self.assertEqual(LOCK["weight_identity"], rep["weight"]["identity"])
        self.assertEqual(LOCK["binding_revision"], rep["binding_revision"])
        self.assertEqual(LOCK["sha256"], rep["sha256"])

    def test_revision_differs_between_bindings(self):
        self.assertNotEqual(IDENT["original"]["binding_revision"],
                            IDENT["repaired"]["binding_revision"])
