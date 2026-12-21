# -*- coding: utf-8 -*-
import unittest
from core.pose_targets import target_from_part_row
from core.pose_localization import validate_target


def _scope():
    return {
        "source_hash": "scope-abc",
        "mesh_order": ["body", "coat"],
        "vertex_counts": {"body": 4, "coat": 3},
        "tri_counts": {"body": 2, "coat": 1},
        "mesh_source_hashes": {"body": "mesh-body", "coat": "mesh-coat"},
        "face_order_hashes": {"body": "fo-body", "coat": "fo-coat"},
        "mesh_parts": {"body": "body", "coat": "clothing"},
        "parts": {"body": {"meshes": ["body"]}, "clothing": {"meshes": ["coat"]}},
    }


def _row(**kw):
    r = {"part": "coat", "class": "cloth", "p999": 9.0, "worst_bone": "DEF-thigh.R",
         "deg": 60.0, "worst_edge": [1, 2], "worst_faces": [0]}
    r.update(kw)
    return r


class PoseTargetProductionTest(unittest.TestCase):
    def test_global_offsets_and_two_level_hashes(self):
        t, why = target_from_part_row(_row(), _scope())
        self.assertEqual(why, "")
        self.assertEqual(t["mesh_id"], "coat")
        self.assertEqual(t["vertex_offset"], 4)
        self.assertEqual(t["vertex_ids"], [5, 6])
        self.assertEqual(t["face_ids"], [2])
        self.assertEqual(t["mesh_source_hash"], "mesh-coat")
        self.assertEqual(t["mesh_scope_source_hash"], "scope-abc")
        self.assertEqual(t["face_order_hash"], "fo-coat")
        self.assertEqual(t["mesh_part"], "clothing")
        self.assertEqual(t["bone"], "DEF-thigh.R")
        self.assertEqual(t["pose_deg"], 60.0)
        self.assertEqual(validate_target(t, mesh_scope=_scope()), [])

    def test_missing_local_geometry_is_refused_not_guessed(self):
        for patch, want in [
            ({"worst_edge": None}, "worst_edge_missing"),
            ({"worst_edge": [0, 9]}, "worst_edge_out_of_mesh_range"),
            ({"worst_faces": [1]}, "worst_faces_out_of_mesh_range"),
            ({"part": "hair"}, "mesh_not_in_scope"),
            ({"worst_bone": ""}, "bone_missing"),
        ]:
            t, why = target_from_part_row(_row(**patch), _scope())
            self.assertIsNone(t, patch)
            self.assertTrue(why.startswith(want), (patch, why, want))

    def test_mesh_hash_cannot_be_replaced_by_scope_hash(self):
        s = _scope()
        t, why = target_from_part_row(_row(), s)
        self.assertEqual(why, "")
        s2 = dict(s, mesh_source_hashes={"body": "mesh-body", "coat": "other"})
        # 旧证据拿整体 scope 摘要冒充单网格摘要 → 必须拒绝。
        legacy = dict(t, mesh_source_hash=s["source_hash"])
        self.assertIn("mesh_source_hash_mismatch", validate_target(legacy, mesh_scope=s))
        # 换网格后摘要变了，旧 target 不能通过。
        self.assertIn("mesh_source_hash_mismatch", validate_target(t, mesh_scope=s2))
        # 同网格摘要但整体 scope 变了，旧 target 也不能通过。
        self.assertIn("mesh_scope_source_hash_mismatch",
                      validate_target(t, mesh_scope=dict(s, source_hash="scope-other")))

    def test_scope_hash_mismatch_rejected(self):
        s = _scope()
        t, _ = target_from_part_row(_row(), s)
        bad = dict(t, mesh_scope_source_hash="scope-other")
        self.assertIn("mesh_scope_source_hash_mismatch",
                      validate_target(bad, mesh_scope=s))

    def test_swapped_mesh_order_changes_global_ids_not_mesh_hash(self):
        s = _scope()
        s2 = dict(s, mesh_order=["coat", "body"])
        r = {"worst_bone": "b", "deg": 1.0, "mesh_part": "clothing"}
        t1, _ = target_from_part_row(_row(part="body", worst_edge=[0, 1], worst_faces=[0]), s)
        t2, _ = target_from_part_row(_row(part="body", worst_edge=[0, 1], worst_faces=[0]), s2)
        self.assertEqual(t1["vertex_offset"], 0)
        self.assertEqual(t2["vertex_offset"], 3)
        self.assertEqual(t1["face_ids"], [0])
        self.assertEqual(t2["face_ids"], [1])
        self.assertEqual(t1["mesh_source_hash"], t2["mesh_source_hash"])
        self.assertEqual(t1["face_order_hash"], t2["face_order_hash"])

    def test_face_order_digest_binds_triangle_sequence(self):
        from core.pose_targets import tri_order_digest
        a = tri_order_digest([0, 1, 2, 2, 3, 0])
        b = tri_order_digest([2, 3, 0, 0, 1, 2])
        c = tri_order_digest([0, 2, 1, 2, 3, 0])
        self.assertEqual(len(a), 64)
        self.assertNotEqual(a, b, "三角重排必须改变 face_order_hash")
        self.assertNotEqual(a, c, "面内顶点序改变也必须改变 face_order_hash")
        s = _scope(); s["face_order_hashes"] = {"coat": b}
        self.assertIn("face_order_hash_mismatch",
                      validate_target({**target_from_part_row(_row(), _scope())[0],
                                       "face_order_hash": a}, mesh_scope=s))
        s2 = _scope(); del s2["face_order_hashes"]["coat"]
        t, why = target_from_part_row(_row(), s2)
        self.assertIsNone(t)
        self.assertEqual(why, "face_order_hash_missing")
        s3 = _scope(); del s3["face_order_hashes"]
        self.assertIn("face_order_hash_unavailable",
                      validate_target(target_from_part_row(_row(), _scope())[0], mesh_scope=s3))


if __name__ == "__main__":
    unittest.main()
