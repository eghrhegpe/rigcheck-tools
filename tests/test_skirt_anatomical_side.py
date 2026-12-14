"""第十二轮 P0/P1：解剖侧身份 与 负样本/Precision 语义。

两条硬要求（用户指定验收门）：
  ① 故意交换 anatomical_side 后，身份校验必须拒绝；
  ② 无负样本时 Precision 必须 None；有独立负样本才计算，UNKNOWN 不得并入负样本。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "skirt"))

import skirt_anatomical_side as AS  # noqa: E402
import skirt_proxy_coverage as PC  # noqa: E402

AUDIT = {
    "rest_pose": {"frame": 1},
    "bones": {"DEF-thigh.L": {"head_x": 0.0308}, "DEF-thigh.R": {"head_x": -0.0308},
              "DEF-spine": {"head_x": 0.0}},
    "meshes": {"leg_L": {"centroid_x": -0.0479}, "leg_R": {"centroid_x": 0.0481},
               "cloth_top": {"centroid_x": 0.0028}},
    "directions": [{"direction_id": "left", "driver_bone": "DEF-thigh.L"},
                   {"direction_id": "right", "driver_bone": "DEF-thigh.R"}],
}
TOPO = "f3616e21144478e5"


class AnatomicalSide(unittest.TestCase):
    def setUp(self):
        self.t = AS.build(AUDIT)

    def test_direction_label_is_not_anatomy(self):
        self.assertEqual(self.t["directions"]["left"]["anatomical_side"], AS.RIGHT)
        self.assertEqual(self.t["directions"]["right"]["anatomical_side"], AS.LEFT)

    def test_midline_not_forced_into_left_right(self):
        self.assertEqual(AS.side_from_x(0.0028), AS.MIDLINE)

    def test_bones_keep_own_name_side_for_crosscheck(self):
        self.assertEqual(self.t["bones"]["DEF-thigh.L"]["bone_name_side"], AS.LEFT)
        self.assertEqual(self.t["bones"]["DEF-thigh.L"]["anatomical_side"], AS.RIGHT)

    def test_identity_block_carries_both_fields(self):
        f = AS.identity_side_fields(self.t, "left")
        self.assertEqual(f["direction_id"], "left")
        self.assertEqual(f["anatomical_side"], "RIGHT")
        self.assertEqual(f["driver_bone"], "DEF-thigh.L")
        self.assertEqual(f["anatomical_side_source"], "REST_GEOMETRY_AUDIT")

    def test_swapped_anatomical_side_is_rejected(self):
        exp = AS.identity_side_fields(self.t, "left")
        bad = dict(exp, anatomical_side="LEFT")
        with self.assertRaises(AS.SideError) as c:
            AS.check_identity(exp, bad)
        self.assertEqual(c.exception.code, "SIDE_IDENTITY_MISMATCH")

    def test_unknown_side_not_accepted_in_identity(self):
        exp = AS.identity_side_fields(self.t, "left")
        with self.assertRaises(AS.SideError) as c:
            AS.check_identity(exp, dict(exp, anatomical_side=AS.UNKNOWN))
        self.assertEqual(c.exception.code, "SIDE_UNKNOWN_NOT_ACCEPTED")

    def test_driver_side_conflict_raises(self):
        t = dict(AUDIT)
        t["directions"] = [{"direction_id": "left", "driver_bone": "DEF-thigh.L"}]
        tbl = AS.build(t)
        tbl["directions"]["left"]["anatomical_side"] = "LEFT"     # 人为改坏
        with self.assertRaises(AS.SideError) as c:
            AS._validate(tbl)
        self.assertEqual(c.exception.code, "SIDE_DRIVER_CONFLICT")

    def test_proxy_side_from_mesh(self):
        self.assertEqual(AS.proxy_anatomical_side(self.t, "leg_L"), AS.LEFT)
        self.assertEqual(AS.proxy_anatomical_side(self.t, "leg_R"), AS.RIGHT)


def _truth(points):
    return {"schema": PC.TRUTH_SCHEMA, "frame": 30, "threshold_mm": 10.0,
            "sampling": {"rule": "x", "topology": TOPO},
            "points": [{"sample_id": "%s|%s|v:%d|r:%s" % (m, TOPO, i, r), "mesh": m,
                        "topology": TOPO, "vertex_id": i, "region": r,
                        "world_position": p, "depth_mm": d, "validity": "VALID"}
                       for (m, i, r, p, d) in points]}


def _neg(points, schema=PC.NEG_SCHEMA):
    return {"schema": schema, "topology": TOPO,
            "points": [{"sample_id": "%s|%s|v:%d|r:%s" % (m, TOPO, i, r), "mesh": m,
                        "topology": TOPO, "vertex_id": i, "region": r,
                        "world_position": p, "class": "NEGATIVE", "validity": "VALID"}
                       for (m, i, r, p) in points]}


CAP = {"id": "thigh_leg_L", "type": "capsule", "provenance": "t", "anatomical_side": "LEFT",
       "a": [0.0, 0.0, 0.0], "b": [0.0, 0.0, -0.4], "radius_m": 0.05, "tol_mm": 0.0}


class Precision(unittest.TestCase):
    def _spec(self):
        return {"schema": PC.SPEC_SCHEMA, "proxies": [CAP], "absent": []}

    def test_no_negatives_means_none(self):
        doc = PC.evaluate(_truth([("cloth_long", 1, "thigh", [0, 0, -0.2], 20.0)]), self._spec())
        self.assertIsNone(doc["precision"])
        self.assertEqual(doc["precision_status"], "NO_NEGATIVE_SET")

    def test_negatives_enable_precision(self):
        doc = PC.evaluate(_truth([("cloth_long", 1, "thigh", [0, 0, -0.2], 20.0)]), self._spec(),
                          negatives=_neg([("cloth_long", 2, "thigh", [0.2, 0, -0.2])]))
        self.assertEqual(doc["precision_status"], "COMPUTED")
        self.assertEqual(doc["precision"]["thigh"]["thigh_leg_L"], 1.0)   # 负样本在胶囊外 = 无 FP

    def test_negative_inside_proxy_counts_as_fp(self):
        doc = PC.evaluate(_truth([("cloth_long", 1, "thigh", [0, 0, -0.2], 20.0)]), self._spec(),
                          negatives=_neg([("cloth_long", 2, "thigh", [0.01, 0, -0.2])]))
        p = doc["precision"]["thigh"]["thigh_leg_L"]
        self.assertAlmostEqual(p, 0.5)          # TP=1 FP=1

    def test_bad_negative_schema_is_invalid(self):
        doc = PC.evaluate(_truth([("cloth_long", 1, "thigh", [0, 0, -0.2], 20.0)]), self._spec(),
                          negatives=_neg([("cloth_long", 2, "thigh", [0.2, 0, -0.2])], schema="bogus"))
        self.assertEqual(doc["precision_status"], "INVALID_NEGATIVE_SET")
        self.assertIsNone(doc["precision"])

    def test_empty_negative_set_is_not_perfect_precision(self):
        doc = PC.evaluate(_truth([("cloth_long", 1, "thigh", [0, 0, -0.2], 20.0)]), self._spec(),
                          negatives=_neg([]))
        self.assertEqual(doc["precision_status"], "EMPTY_NEGATIVE_SET")
        self.assertIsNone(doc["precision"])


class SideAwareness(unittest.TestCase):
    def test_cross_vs_same_side_counted(self):
        spec = {"schema": PC.SPEC_SCHEMA, "absent": [], "proxies": [
            dict(CAP, id="thigh_leg_R", anatomical_side="RIGHT", a=[-0.05, 0, 0], b=[-0.05, 0, -0.4]),
            dict(CAP, id="thigh_leg_L", anatomical_side="LEFT", a=[0.05, 0, 0], b=[0.05, 0, -0.4]),
        ]}
        truth = _truth([("cloth_long", 1, "thigh", [-0.05, 0, -0.2], 20.0),
                        ("cloth_long", 2, "thigh", [0.05, 0, -0.2], 20.0)])
        doc = PC.evaluate(truth, spec, driver_side="RIGHT")
        st = doc["side_stats"]
        self.assertEqual(st["hit_by_same_side"], 1)     # 第一个点
        self.assertEqual(st["hit_by_cross_side"], 1)    # 第二个点被 LEFT 胶囊误覆盖
        self.assertEqual(st["hit_by_both"], 0)


if __name__ == "__main__":
    unittest.main()