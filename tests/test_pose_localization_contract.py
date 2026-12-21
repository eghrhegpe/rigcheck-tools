# -*- coding: utf-8 -*-
import unittest
from core.pose_localization import validate_target, validate_localization_row


def _defect():
    return {
        "space": "gltf_yup_world",
        "meshes": [{"name": "body", "offset": 0, "count": 4},
                   {"name": "cloth", "offset": 4, "count": 3}],
        "positions": [0.0] * 21,
        "triangles": [0, 1, 2, 1, 2, 3, 4, 5, 6],
    }


def _scope():
    return {
        "source_hash": "scope123",
        "vertex_counts": {"body": 4, "cloth": 3},
        "parts": {"body": {"meshes": ["body"]}, "clothing": {"meshes": ["cloth"]}},
    }


def _target(**kw):
    t = {
        "schema": "pose_localization_v1", "mesh_id": "cloth", "mesh_part": "clothing",
        "mesh_source_hash": "scope123", "space": "gltf_yup_world",
        "vertex_offset": 4, "vertex_count": 3, "vertex_ids": [4, 5, 6],
        "face_ids": [2], "bone": "DEF-thigh.R", "pose_deg": 60.0, "class": "cloth",
    }
    t.update(kw)
    return t


class PoseLocalizationContractTest(unittest.TestCase):
    def test_valid_target_against_defect_and_scope(self):
        self.assertEqual(validate_target(_target(), defect=_defect(), mesh_scope=_scope()), [])

    def test_structural_and_range_failures(self):
        bad_cases = [
            ({"schema": "v0"}, "schema_mismatch"),
            ({"mesh_id": ""}, "mesh_id_missing"),
            ({"space": "blender_zup"}, "space_mismatch"),
            ({"pose_deg": float("nan")}, "pose_deg_invalid"),
            ({"vertex_ids": []}, "vertex_ids_empty"),
            ({"vertex_ids": [4, 4]}, "vertex_ids_duplicate"),
            ({"face_ids": [-1]}, "face_ids_invalid_item:0"),
            ({"mesh_source_hash": ""}, "mesh_source_hash_missing"),
        ]
        for patch, want in bad_cases:
            self.assertIn(want, validate_target(_target(**patch)))
        self.assertIn("mesh_id_not_in_defect",
                      validate_target(_target(mesh_id="hair"), defect=_defect()))
        self.assertIn("mesh_range_mismatch",
                      validate_target(_target(vertex_offset=0), defect=_defect()))
        self.assertIn("vertex_out_of_mesh_range:0",
                      validate_target(_target(vertex_ids=[0]), defect=_defect()))
        self.assertIn("face_outside_mesh:0",
                      validate_target(_target(face_ids=[0]), defect=_defect()))
        self.assertIn("vertex_ids_do_not_touch_face_ids",
                      validate_target(_target(vertex_ids=[6], face_ids=[2]),
                                      defect={**_defect(), "triangles": [0, 1, 2, 1, 2, 3, 4, 0, 1]}))
        self.assertIn("mesh_source_hash_mismatch",
                      validate_target(_target(mesh_source_hash="other"), mesh_scope=_scope()))
        self.assertIn("mesh_part_mismatch",
                      validate_target(_target(mesh_part="body"), mesh_scope=_scope()))

    def test_optional_target_keeps_old_evidence_compatible(self):
        self.assertEqual(validate_localization_row({"part": "cloth", "bone": "b", "deg": 30}), [])
        self.assertEqual(validate_localization_row({"part": "cloth", "target": _target()}),
                         validate_target(_target()))
        self.assertEqual(validate_localization_row({"target": {}}), ["schema_mismatch", "mesh_id_missing",
                         "bone_missing", "mesh_source_hash_missing", "space_mismatch",
                         "pose_deg_invalid", "vertex_offset_invalid", "vertex_count_invalid",
                         "vertex_ids_not_list", "face_ids_not_list"])


if __name__ == "__main__":
    unittest.main()
