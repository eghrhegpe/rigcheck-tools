"""第十轮 P0：实验身份门禁的负向测试。缺字段/null/格式坏/值不符都必须失败，且失败码可区分。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_experiment_identity as XI  # noqa: E402

LOCK = {
    "schema": "skirt_identity_lock/1",
    "sha256": "6640e82884c767207f1e0c4bc4b6b9009f3f767f069e023a9c52c74843d3f2b2",
    "skeleton_identity": "4a3ba07337112d04",
    "geometry_identity": "f3616e21144478e5",
    "weight_identity": "65960b9435ac2fcc",
    "binding_revision": "6e782c6305cca391",
    "driver_revision": "bf-2",
    "follow_config_id": "7fb0f07055166269",
}


def _actual(mode="bone_follow", **over):
    exp = XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", mode)
    a = dict(exp)
    a["motion_axis"] = "lat"
    a.update(over)
    return a


class IdentityGate(unittest.TestCase):
    def test_happy_path_passes(self):
        XI.validate_identity(XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", "bone_follow"),
                             _actual())

    def test_missing_key_is_not_silently_filled(self):
        a = _actual()
        del a["weight_identity"]
        with self.assertRaises(XI.IdentityError) as c:
            XI.validate_identity(XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", "bone_follow"), a)
        self.assertEqual(c.exception.code, "MISSING_IDENTITY")
        self.assertEqual(c.exception.key, "weight_identity")

    def test_null_identity_rejected(self):
        with self.assertRaises(XI.IdentityError) as c:
            XI.validate_identity(XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", "bone_follow"),
                                 _actual(binding_revision=None))
        self.assertEqual(c.exception.code, "NULL_IDENTITY")

    def test_bad_format_rejected(self):
        with self.assertRaises(XI.IdentityError) as c:
            XI.validate_identity(XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", "bone_follow"),
                                 _actual(weight_identity="NOT-A-HASH"))
        self.assertEqual(c.exception.code, "BAD_IDENTITY_FORMAT")

    def test_weight_mismatch_rejected(self):
        with self.assertRaises(XI.IdentityError) as c:
            XI.validate_identity(XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", "bone_follow"),
                                 _actual(weight_identity="b6edf8e68904a00f"))
        self.assertEqual(c.exception.code, "IDENTITY_MISMATCH")
        self.assertEqual(c.exception.key, "weight_identity")

    def test_skeleton_match_does_not_excuse_weight(self):
        """骨架签名相同不能替代权重身份检查（用户明令）。"""
        a = _actual(weight_identity="b6edf8e68904a00f")
        self.assertEqual(a["skeleton_identity"], LOCK["skeleton_identity"])
        with self.assertRaises(XI.IdentityError):
            XI.validate_identity(XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", "bone_follow"), a)

    def test_static_allows_null_config_but_runtime_requires_it(self):
        st = _actual(mode="static")
        XI.validate_identity(XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", "static"), st)
        with self.assertRaises(XI.IdentityError) as c:
            XI.validate_identity(XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", "bone_follow"),
                                 _actual(follow_config_id=None))
        self.assertEqual(c.exception.code, "NULL_IDENTITY")

    def test_static_with_config_is_incoherent(self):
        with self.assertRaises(XI.IdentityError) as c:
            XI.validate_identity(XI.expected_from_lock(LOCK, "0123456789abcdef", "hip_flexion", "static"),
                                 _actual(mode="static", follow_config_id="7fb0f07055166269",
                                         baseline_class="static_diagnostic"))
        # 字段级先抓到更具体的 UNEXPECTED_IDENTITY；INCOHERENT_CASE 留给「两边都说自己是 static」的自相矛盾
        self.assertIn(c.exception.code, ("INCOHERENT_CASE", "UNEXPECTED_IDENTITY"))

    def test_abduction_on_world_y_rejected(self):
        a = _actual()
        a["family_id"] = "hip_abduction"
        a["motion_axis"] = "world_y"
        with self.assertRaises(XI.IdentityError) as c:
            XI.check_coherence(a)
        self.assertEqual(c.exception.code, "MOTION_IDENTITY_INVALID")

    def test_bad_lock_schema(self):
        import json, tempfile
        p = Path(tempfile.mkdtemp()) / "lock.json"
        p.write_text(json.dumps({"schema": "nope"}), encoding="utf-8")
        with self.assertRaises(XI.IdentityError) as c:
            XI.load_lock(p)
        self.assertEqual(c.exception.code, "BAD_LOCK_SCHEMA")

    def test_verdict_identity_rejected_wins(self):
        self.assertEqual(XI.verdict([]), "UNVERIFIED")
        self.assertEqual(XI.verdict([{"status": "OK"}]), "MEASURED")
        self.assertEqual(XI.verdict([{"status": "OK"}, {"status": "IDENTITY_REJECTED"}]), "IDENTITY_REJECTED")


if __name__ == "__main__":
    unittest.main()