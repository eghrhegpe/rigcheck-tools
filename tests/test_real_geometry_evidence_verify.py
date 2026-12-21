# -*- coding: utf-8 -*-
"""真实 G1 geometry evidence verifier 回归：合法穿模通过，改面号/挪点/改面序必须拒绝。"""
import hashlib
import json
import pathlib
import sys
import tempfile
import unittest

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.mesh_io import load_obj_faces  # noqa: E402
from core.self_intersect import _pair_kind, _penetration_components, triangulate  # noqa: E402
from tools.viewer.real_geometry_evidence_verify import verify_geometry  # noqa: E402


OBJ = """v -1 0 0
v 1 0 0
v 0 1 0
v 0 0 -1
v 0 0 1
v 0 0.5 0.2
f 1 2 3
f 4 5 6
"""


class RealGeometryEvidenceVerifyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.obj = pathlib.Path(self.tmp.name) / "cross.obj"
        self.obj.write_text(OBJ, encoding="utf-8")
        _nv, (xs, ys, zs), faces, _remap, _weld = load_obj_faces(str(self.obj))
        coords = np.stack([xs, ys, zs], axis=1).astype(float)
        tris = triangulate(faces).astype(np.int64)
        a, b = coords[tris[0]], coords[tris[1]]
        kind, pos, _ex = _pair_kind(a, b, 1e-7)
        self.assertEqual(kind, "TRANSVERSE")
        _d, pen, out = _penetration_components(a, b, 1e-7)
        full_sha = hashlib.sha256(self.obj.read_bytes()).hexdigest()
        flat = tris.astype("<u4").reshape(-1).tobytes()
        self.report = {
            "src_sha": full_sha[:16],
            "readouts": {"tri_equiv": 2},
            "checks": [{
                "code": "SELF_INTERSECT", "exec": "OK", "level": "BLOCKED",
                "face_order": {"source_sha256": full_sha,
                               "indices_sha256": hashlib.sha256(flat).hexdigest()},
                "evidence": [{"face_a": 0, "face_b": 1, "type": kind,
                              "position": [round(float(x), 6) for x in pos],
                              "pen_mm": round(pen * 1000, 2), "out_mm": round(out * 1000, 2)}],
            }],
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_intersection_passes_and_identifies_pair(self):
        out = verify_geometry(self.obj, self.report)
        self.assertTrue(out["ok"], out["errors"])
        self.assertEqual(out["faces"], [0, 1])
        rec = out["evidence"][0]
        self.assertTrue(rec["position_on_face_a"] and rec["position_on_face_b"])
        self.assertTrue(rec["non_adjacent"] and rec["triangles_intersect"])

    def test_wrong_face_number_is_rejected(self):
        bad = json.loads(json.dumps(self.report))
        bad["checks"][0]["evidence"][0]["face_b"] = 0
        self.assertFalse(verify_geometry(self.obj, bad)["ok"])

    def test_moved_position_is_rejected(self):
        bad = json.loads(json.dumps(self.report))
        bad["checks"][0]["evidence"][0]["position"] = [10.0, 10.0, 10.0]
        out = verify_geometry(self.obj, bad)
        self.assertFalse(out["ok"])
        self.assertFalse(out["evidence"][0]["position_is_intersection_point"])

    def test_reordered_stage_triangles_are_rejected(self):
        stage = {
            "stage_source_sha256": self.report["checks"][0]["face_order"]["source_sha256"],
            "positions": [[-1, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, -1], [0, 0, 1], [0, 0.5, 0.2]],
            "triangles": [3, 4, 5, 0, 1, 2],
        }
        out = verify_geometry(self.obj, self.report, stage)
        self.assertFalse(out["ok"])
        self.assertFalse(out["stage"]["checks"]["stage_triangles_match_obj_triangulation"])


if __name__ == "__main__":
    unittest.main()