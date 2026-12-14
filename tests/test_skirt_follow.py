"""test_skirt_follow.py — 跟随层与协议 v2 的纯 python 钉子（不开 Blender）

钉什么：
    1. `follow_config_id` 是参数指纹：改一个参数就换身份，同名模式不同参数不许共享协议；
    2. `layer_gain` 三层相加必须 = 1.0（否则末端到不了腿的摆角，跟着跟但跟不上）；
    3. 协议 v2：static 必须 `follow_config_id=null` + `baseline_class=static_diagnostic`；
       非 static 必须 16 位 id + `baseline_class=runtime`；缺字段直接抛；
    4. 同一姿势下 static 与 bone_follow 的 `protocol_id` 必须不同（读数不许互相顶替）；
    5. v1 证据仍可复核：老 protocol 块不声明 schema 也能算出原 id。
"""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent          # _rigcheck/
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "skirt"))

import skirt_follow as F       # noqa: E402
import skirt_protocol as P     # noqa: E402

BASE = dict(drive_script_sha256="x", frame_range=[1, 60], frame_step=1,
            measurement_version="m", thresh_mm=10.0, coordinate="c",
            skeleton_fingerprint="s", count_semantics="n",
            angle_deg=50.0, bone="DEF-thigh.R", objs="cloth_long,cloth_top",
            legs="leg_L,leg_R", legbones="DEF-thigh.L,DEF-shin.L", mesh_fingerprint="mf",
            axis="lat", motion_family="hip_flexion", axis2=None, angle2_deg=0.0)
STATIC = dict(BASE, follow_mode="static", follow_config_id=None, collision_mode="none",
              driver_revision="none", baseline_class="static_diagnostic")


class FollowConfig(unittest.TestCase):
    def test_config_id_is_parameter_fingerprint(self):
        a = F.config_id(F.params_of())
        b = F.config_id(F.params_of(layer_gain=[0.2, 0.3, 0.5]))
        c = F.config_id(F.params_of(revision="bf-3"))
        self.assertEqual(len(a), 16)
        self.assertNotEqual(a, b)
        self.assertNotEqual(a, c)

    def test_config_id_is_stable(self):
        self.assertEqual(F.config_id(F.params_of()), F.config_id(F.params_of()))

    def test_layer_gain_sums_to_one(self):
        self.assertAlmostEqual(sum(F.DEFAULT_PARAMS["layer_gain"]), 1.0, places=9)

    def test_params_are_json_serialisable(self):
        import json
        json.dumps(F.DEFAULT_PARAMS, sort_keys=True)


class ProtocolV2(unittest.TestCase):
    def test_static_requires_null_config(self):
        ok = P.build(STATIC, schema=P.SCHEMA_V2)
        self.assertEqual(ok["parts"]["follow_mode"], "static")
        bad = dict(STATIC, follow_config_id="0" * 16)
        with self.assertRaises(P.ProtocolError):
            P.build(bad, schema=P.SCHEMA_V2)

    def test_runtime_requires_config_and_class(self):
        run = dict(STATIC, follow_mode="bone_follow", follow_config_id=F.config_id(),
                   driver_revision="bf-2", baseline_class="runtime")
        self.assertEqual(P.build(run, schema=P.SCHEMA_V2)["parts"]["baseline_class"], "runtime")
        with self.assertRaises(P.ProtocolError):
            P.build(dict(run, follow_config_id=None), schema=P.SCHEMA_V2)
        with self.assertRaises(P.ProtocolError):
            P.build(dict(run, baseline_class="static_diagnostic"), schema=P.SCHEMA_V2)

    def test_static_and_bone_follow_are_different_protocols(self):
        s = P.build(STATIC, schema=P.SCHEMA_V2)
        b = P.build(dict(STATIC, follow_mode="bone_follow", follow_config_id=F.config_id(),
                         driver_revision="bf-2", baseline_class="runtime"),
                    schema=P.SCHEMA_V2)
        self.assertNotEqual(s["protocol_id"], b["protocol_id"])
        self.assertEqual(s["family_id"], b["family_id"], "同一把尺：驱动脚本/帧范围没变")

    def test_missing_follow_field_is_rejected(self):
        broken = dict(STATIC)
        broken.pop("collision_mode")
        with self.assertRaises(P.ProtocolError):
            P.build(broken, schema=P.SCHEMA_V2)

    def test_v1_still_verifiable(self):
        legacy = {k: v for k, v in BASE.items() if k not in P.FOLLOW_KEYS}
        v1 = P.build(legacy, schema=P.SCHEMA_V1)
        self.assertEqual(P.verify(v1), [])
        self.assertEqual(P.schema_of(v1), P.SCHEMA_V1)


class Identity(unittest.TestCase):
    KEYS = ("asset_identity", "geometry_revision", "skeleton_revision", "weight_revision",
            "pose_protocol", "motion_family", "coordinate_axis", "follow_mode",
            "follow_config_id", "collision_mode", "measurement_revision")

    def test_identity_block_is_complete(self):
        blk = P.identity({k: "v" for k in self.KEYS})
        self.assertEqual(len(blk["identity_id"]), 16)
        self.assertEqual(set(self.KEYS) | {"identity_id"}, set(blk))

    def test_identity_requires_every_field(self):
        with self.assertRaises(P.ProtocolError):
            P.identity({k: "v" for k in self.KEYS[:-1]})


if __name__ == "__main__":
    unittest.main(verbosity=2)