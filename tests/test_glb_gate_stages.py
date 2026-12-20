# -*- coding: utf-8 -*-
"""glb_gate 拆分后的阶段边界测试：多 mesh/primitive、多 skin、零权重、越界关节、
非法 accessor、缺失拆件报告与组合缺陷，全部走合成 GLB 不依赖外部资产。"""
from __future__ import annotations

import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.glb import glb_gate  # noqa: E402


def _pad(b, fill=b"\x00"):
    return b + fill * (-len(b) % 4)


def build_glb(path, gltf, bin_bytes=b""):
    js = _pad(json.dumps(gltf).encode(), b" ")
    chunks = struct.pack("<II", len(js), 0x4E4F534A) + js
    if bin_bytes:
        bb = _pad(bin_bytes)
        chunks += struct.pack("<II", len(bb), 0x004E4942) + bb
    path.write_bytes(struct.pack("<III", 0x46546C67, 2, 12 + len(chunks)) + chunks)


def make_payload(positions, joints, weights):
    """positions [{x,y,z}], joints [[4]], weights [[4]] -> (bytes, views, accessors)."""
    blobs, views, accessors = [], [], []
    off = 0

    def add_view(data, target):
        nonlocal off
        b = _pad(data)
        views.append({"buffer": 0, "byteOffset": off, "byteLength": len(data), **({"target": target} if target else {})})
        off += len(b)
        blobs.append(b)
        return len(views) - 1

    pos_buf = b"".join(struct.pack("<3f", *p) for p in positions)
    j_buf = b"".join(struct.pack("<4H", *j) for j in joints)
    w_buf = b"".join(struct.pack("<4f", *w) for w in weights)
    pv = add_view(pos_buf, 34962)
    jv = add_view(j_buf, 34962)
    wv = add_view(w_buf, 34962)
    mn = [min(p[i] for p in positions) for i in range(3)]
    mx = [max(p[i] for p in positions) for i in range(3)]
    accessors += [
        {"bufferView": pv, "componentType": 5126, "count": len(positions), "type": "VEC3", "min": mn, "max": mx},
        {"bufferView": jv, "componentType": 5123, "count": len(joints), "type": "VEC4"},
        {"bufferView": wv, "componentType": 5126, "count": len(weights), "type": "VEC4"},
    ]
    return b"".join(blobs), views, accessors


def two_primitive_gltf():
    p1 = make_payload(
        [(0, 0, 0), (1, 0, 0)], [[0, 1, 0, 0], [0, 1, 0, 0]], [[1, 0, 0, 0], [1, 0, 0, 0]])
    p2 = make_payload(
        [(0, 1, 0), (1, 1, 0)], [[2, 0, 0, 0], [2, 0, 0, 0]], [[0, 0, 0, 0], [0.5, 0.2, 0, 0]])
    # second primitive shifts its accessors by len(p1 accessors)
    bin1, views1, acc1 = p1
    bin2, views2, acc2 = p2
    shift = len(views1)
    for v in views2:
        v["byteOffset"] += len(bin1)
    for a in acc2:
        a["bufferView"] += shift
    gltf = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": len(bin1) + len(bin2)}],
        "bufferViews": views1 + views2,
        "accessors": acc1 + acc2,
        "nodes": [{"name": "root"}, {"name": "a"}, {"name": "b"}],
        "skins": [{"joints": [0, 1, 2]}],
        "meshes": [
            {"primitives": [{"attributes": {"POSITION": 0, "JOINTS_0": 1, "WEIGHTS_0": 2}}]},
            {"primitives": [{"attributes": {"POSITION": 3, "JOINTS_0": 4, "WEIGHTS_0": 5}}]},
        ],
    }
    return gltf, bin1 + bin2


class TestGlbGateStages(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.dir = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def gate_on(self, gltf, bin_bytes=b""):
        p = self.dir / "case.glb"
        build_glb(p, gltf, bin_bytes)
        return glb_gate.gate(str(p), reports_dir=str(self.dir / "reports"))

    def test_multi_mesh_primitive_global_vertex_ids(self):
        gltf, b = two_primitive_gltf()
        rec = self.gate_on(gltf, b)
        self.assertEqual(rec["vertices"], 4)
        self.assertEqual(rec["primitives"], 2)
        by = {f["code"]: f for f in rec["findings"]}
        self.assertIn("UNWEIGHTED_VERTS", by)
        self.assertEqual(by["UNWEIGHTED_VERTS"]["where"]["verts"], [2])
        self.assertIn("WEIGHT_SUM", by)
        self.assertEqual(by["WEIGHT_SUM"]["where"]["rows"], [2, 3])

    def test_multi_skin_warn(self):
        gltf, b = two_primitive_gltf()
        gltf["skins"].append({"joints": [0, 1]})
        rec = self.gate_on(gltf, b)
        codes = [f["code"] for f in rec["findings"]]
        self.assertIn("MULTI_SKIN_ANATOMY", codes)
        self.assertEqual(rec["joints"], 5)

    def test_zero_weight_and_out_of_range_joint(self):
        data = make_payload(
            [(0, 0, 0), (1, 0, 0)],
            [[99, 0, 0, 0], [0, 1, 0, 0]],
            [[1, 0, 0, 0], [0, 0, 0, 0]])
        b, views, acc = data
        gltf = {
            "asset": {"version": "2.0"}, "buffers": [{"byteLength": len(b)}],
            "bufferViews": views, "accessors": acc,
            "nodes": [{"name": "root"}, {"name": "a"}],
            "skins": [{"joints": [0, 1]}],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "JOINTS_0": 1, "WEIGHTS_0": 2}}]}],
        }
        rec = self.gate_on(gltf, b)
        by = {f["code"]: f for f in rec["findings"]}
        self.assertIn("JOINT_INDEX_OOR", by)
        self.assertEqual(by["JOINT_INDEX_OOR"]["where"]["joint"], 99)
        self.assertIn("UNWEIGHTED_VERTS", by)
        self.assertEqual(by["UNWEIGHTED_VERTS"]["where"]["count"], 1)
        self.assertEqual(rec["verdict"], "FAIL")

    def test_invalid_accessor_reports_parse_fail(self):
        gltf, b = two_primitive_gltf()
        gltf["meshes"][0]["primitives"][0]["attributes"]["POSITION"] = 99
        rec = self.gate_on(gltf, b)
        self.assertEqual(rec["verdict"], "FAIL")
        self.assertEqual(rec["findings"][0]["code"], "PARSE")

    def test_missing_split_report_does_not_fake_fail(self):
        gltf, b = two_primitive_gltf()
        rec = self.gate_on(gltf, b)
        self.assertNotIn("split", rec)
        self.assertNotIn("SPLIT_NOT_ACCEPTED", [f["code"] for f in rec["findings"]])

    def test_combined_defects_keep_stage_order(self):
        gltf, b = two_primitive_gltf()
        gltf["skins"].append({"joints": [0, 1]})
        rec = self.gate_on(gltf, b)
        codes = [f["code"] for f in rec["findings"]]
        self.assertLess(codes.index("MULTI_SKIN_ANATOMY"), codes.index("UNWEIGHTED_VERTS"))
        self.assertLess(codes.index("UNWEIGHTED_VERTS"), codes.index("WEIGHT_SUM"))
        self.assertEqual(rec["verdict"], "FAIL")


if __name__ == "__main__":
    unittest.main()
