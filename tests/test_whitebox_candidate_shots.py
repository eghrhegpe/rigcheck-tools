# -*- coding: utf-8 -*-
"""test_whitebox_candidate_shots.py — 候选局部几何截图与标注模板契约测试。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.experiment import whitebox_candidate_shots as shots  # noqa: E402
from diagnostics.experiment import whitebox_label_sheet as ls  # noqa: E402
from diagnostics.experiment import whitebox_challenge as wc  # noqa: E402
from proc_io import run_capture  # noqa: E402


def _write_two_tets(path):
    verts = [
        (0.0, 0.0, 0.0), (0.1, 0.0, 0.0), (0.0, 0.1, 0.0), (0.0, 0.0, 0.1),
        (0.05, 0.05, 0.05), (0.15, 0.05, 0.05), (0.05, 0.15, 0.05), (0.05, 0.05, 0.15),
    ]
    faces = [
        (1, 2, 3), (1, 4, 2), (2, 4, 3), (3, 4, 1),
        (5, 6, 7), (5, 8, 6), (6, 8, 7), (7, 8, 5),
    ]
    lines = ["v %f %f %f" % v for v in verts]
    lines += ["f %d %d %d" % f for f in faces]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


class WhiteboxCandidateShots(unittest.TestCase):
    def test_script_help_without_pythonpath(self):
        with tempfile.TemporaryDirectory() as td:
            result = run_capture([sys.executable, "-E", shots.__file__, "--help"], cwd=td)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--sheet", result.stdout)
    def test_render_manifest_template_and_index(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            obj = td / "two_tets.obj"
            _write_two_tets(obj)
            key = "/reports/two_tets_g1gate.json"
            sheet = {
                "assets": [{
                    "asset": str(obj), "key": key, "items": [
                        {"id": key + "#SI#0-4", "rule": "SELF_INTERSECT",
                         "face_a": 0, "face_b": 4, "type": "TRANSVERSE",
                         "parts": [0, 1], "position": [0.04, 0.04, 0.04],
                         "pen_mm": 12.5, "out_mm": 0.4, "label": None},
                        {"id": key + "#CTRL#1", "rule": "CONTROL", "part": 1,
                         "center": [0.05, 0.05, 0.05], "faces": 4,
                         "reason": "ok", "label": None},
                    ],
                }],
            }
            asset = sheet["assets"][0]
            asset["face_order"] = ls.extract_asset(obj, self_intersect=False)["face_order"]
            asset["source_mesh_sha256"] = asset["face_order"]["source_sha256"]
            for item in asset["items"]:
                item["source_mesh_sha256"] = asset["source_mesh_sha256"]
            from core import mesh_topology
            from core import self_intersect as SI
            topo = mesh_topology.build(str(obj))
            tri = SI.triangulate(topo.faces)
            si = asset["items"][0]
            si["evidence_grade"] = "EXACT"
            si["triangulation_rev"] = ls.TRIANGULATION_REV
            for role, fi in (("a", 0), ("b", 4)):
                vids = [int(v) for v in tri[fi]]
                si["face_%s_vertex_ids" % role] = vids
                si["face_%s_geometry_sha256" % role] = (
                    ls.triangle_geometry_sha256(topo.coords, vids))
            asset["items"][1]["evidence_grade"] = "PART_ONLY"
            for item in asset["items"]:
                item["candidate_ref"] = ls.candidate_ref(asset["face_order"], item)
            sp = td / "sheet.json"
            sp.write_text(json.dumps(sheet, ensure_ascii=False), encoding="utf-8")
            out = td / "out"
            rc = shots.main(["--sheet", str(sp), "--out-dir", str(out), "--zoom"])
            self.assertEqual(rc, 0)
            manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["rendered"], 2)
            self.assertEqual(manifest["failed"], 0)
            zoomed = [c for c in manifest["candidates"] if c["rule"] == "SELF_INTERSECT"][0]
            self.assertIn("zoom_a", zoomed["available_views"])
            self.assertIn("zoom_b", zoomed["available_views"])
            for c in manifest["candidates"]:
                self.assertEqual("zoom_a" in c["available_views"], bool(c.get("zoom_a_png")))
                self.assertEqual("zoom_b" in c["available_views"], bool(c.get("zoom_b_png")))
            self.assertTrue((out / zoomed["zoom_a_png"]).is_file())
            self.assertTrue((out / zoomed["zoom_b_png"]).is_file())
            self.assertNotEqual((out / zoomed["zoom_a_png"]).read_bytes(),
                                (out / zoomed["local_a_png"]).read_bytes())
            for c in manifest["candidates"]:
                rels = [c["local_png"], c["context_png"]]
                for k in ("local_a_png", "local_b_png", "zoom_a_png", "zoom_b_png"):
                    if c.get(k):
                        rels.append(c[k])
                for rel in rels:
                    p = out / rel
                    self.assertTrue(p.exists())
                    with Image.open(p) as im:
                        self.assertEqual(im.size, (shots.W, shots.H))
            tpl = json.loads((out / "labels_template.json").read_text(encoding="utf-8"))
            sid = key + "#SI#0-4"
            self.assertIn(sid, tpl)
            self.assertIsNone(tpl[sid]["label"])
            self.assertEqual(tpl[sid]["candidate_ref"], asset["items"][0]["candidate_ref"])
            self.assertEqual(tpl[sid]["candidate_id"], sid)
            self.assertEqual(tpl[sid]["source_mesh_sha256"], asset["source_mesh_sha256"])
            self.assertEqual(tpl[sid]["evidence_grade"], "EXACT")
            self.assertEqual(manifest["candidates"][0]["face_order"], asset["face_order"])
            self.assertTrue(manifest["candidates"][0]["identity_verified"])
            self.assertEqual(manifest["candidates"][0]["evidence_grade"], "EXACT")
            self.assertEqual(len(tpl[sid]["evidence"]), 6)
            self.assertIn(zoomed["zoom_a_png"], tpl[sid]["evidence"])
            for field in ("annotator", "review_status", "reviewed_at", "basis"):
                self.assertIn(field, tpl[sid])
            self.assertIn("index.md", [p.name for p in out.iterdir()])
            idx = (out / "index.md").read_text(encoding="utf-8")
            self.assertIn(sid, idx)
            self.assertIn("local.png", idx)
            self.assertIn("zoom_a.png", idx)

    def test_live_sheet_rejects_same_path_reordered_faces_and_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            obj = root / "asset.obj"
            _write_two_tets(obj)
            asset = ls.extract_asset(obj, self_intersect=False)
            sp = root / "sheet.json"
            out = root / "out"

            def run():
                sp.write_text(json.dumps({"assets": [asset]}), encoding="utf-8")
                return shots.main(["--sheet", str(sp), "--out-dir", str(out),
                                   "--limit", "1"])

            self.assertEqual(run(), 0)
            manifest = json.loads((out / "manifest.json").read_text())
            candidate = manifest["candidates"][0]
            saved = (out / candidate["local_png"]).read_bytes()
            original = obj.read_text().splitlines()
            obj.write_text("\n".join(original[:8] + original[8:][::-1]) + "\n")
            self.assertEqual(run(), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertEqual(manifest["rendered"], 0)
            self.assertIn("source_mismatch", manifest["errors"][0]["error"])
            self.assertEqual((out / candidate["local_png"]).read_bytes(), saved)
            self.assertEqual(json.loads((out / "labels_template.json").read_text()), {})

            obj.write_text("\n".join(original) + "\n")
            proof = asset["face_order"].copy()
            asset["face_order"]["indices_sha256"] = "0" * 64
            self.assertEqual(run(), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertIn("face_order_mismatch", manifest["errors"][0]["error"])

            asset["face_order"] = proof
            asset["items"][0]["part"] += 1
            self.assertEqual(run(), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertIn("candidate_ref_mismatch", manifest["errors"][0]["error"])

            self.assertEqual(shots.main(["--sheet", str(sp), "--out-dir", str(out),
                                         "--ids", "not-present"]), 2)
            self.assertEqual(json.loads((out / "manifest.json").read_text())["rendered"], 0)
            asset.pop("face_order")
            self.assertEqual(run(), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertIn("missing_source_proof", manifest["errors"][0]["error"])

    def test_si_face_identity_tamper_rejected_even_with_new_ref(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            obj = root / "overlap.obj"
            _write_rotated_pair(obj)
            asset = ls.extract_asset(obj, self_intersect=True)
            si = next(i for i in asset["items"] if i["rule"] == "SELF_INTERSECT")
            sheet = {"assets": [asset]}
            sp = root / "sheet.json"
            out = root / "out"
            sp.write_text(json.dumps(sheet), encoding="utf-8")
            self.assertEqual(shots.main(["--sheet", str(sp), "--out-dir", str(out),
                                         "--ids", si["id"]]), 0)
            si["face_a_vertex_ids"] = [0, 1, 7]
            si["candidate_ref"] = ls.candidate_ref(asset["face_order"], si)
            sp.write_text(json.dumps(sheet), encoding="utf-8")
            self.assertEqual(shots.main(["--sheet", str(sp), "--out-dir", str(out),
                                         "--ids", si["id"]]), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertEqual(manifest["identity_rejected"], 1)
            self.assertIn("face_a_vertex_ids_mismatch",
                          manifest["errors"][0]["error_code"])
            # 恢复顶点 ID，篡改几何指纹并重算 ref → 仍拒绝
            from core import mesh_topology
            from core import self_intersect as SI
            topo = mesh_topology.build(str(obj))
            tri = SI.triangulate(topo.faces)
            si["face_a_vertex_ids"] = [int(v) for v in tri[si["face_a"]]]
            si["face_a_geometry_sha256"] = "0" * 64
            si["candidate_ref"] = ls.candidate_ref(asset["face_order"], si)
            sp.write_text(json.dumps(sheet), encoding="utf-8")
            self.assertEqual(shots.main(["--sheet", str(sp), "--out-dir", str(out),
                                         "--ids", si["id"]]), 1)
            manifest = json.loads((out / "manifest.json").read_text())
            self.assertIn("face_a_geometry_sha256_mismatch",
                          manifest["errors"][0]["error_code"])

    def test_large_part_selects_local_neighborhood_not_first_1500(self):
        n_far, n_near = 1500, 500
        n = n_far + n_near
        coords = np.zeros((n * 3, 3), dtype=float)
        for i in range(n_far):
            x = 10.0 + i * 1e-4
            coords[3 * i:3 * i + 3] = [[x, 0.0, 0.0], [x + 1e-4, 0.0, 0.0],
                                       [x, 1e-4, 0.0]]
        for j in range(n_near):
            k = n_far + j
            y = (j % 50) * 1e-4
            coords[3 * k:3 * k + 3] = [[0.0, y, 0.0], [1e-4, y, 0.0],
                                       [0.0, y + 1e-4, 0.0]]
        tri = np.arange(n * 3, dtype=np.int32).reshape(n, 3)
        tri_parts = np.zeros(n, dtype=np.int32)
        sel = shots._select_highlight(
            {"rule": "PART_WARN", "part": 0, "center": [0.0, 0.0, 0.0]},
            coords, tri, tri_parts)
        self.assertEqual(sel["grade"], "PART_ONLY")
        self.assertTrue(sel["a_idx"])
        self.assertTrue(all(ti >= n_far for ti in sel["a_idx"]))
        self.assertEqual(sel["faint_idx"], set(range(n)))
        self.assertLessEqual(sel["local_r"], 0.35)
        self.assertLessEqual(len(sel["a_idx"]), 350)

    def test_select_items_filters_rule_and_ids(self):
        sheet = {"assets": [{"asset": "a.obj", "items": [
            {"id": "a#SI#1-2", "rule": "SELF_INTERSECT"},
            {"id": "a#WELD#0-1", "rule": "WELD_STUCK"},
            {"id": "a#CTRL#2", "rule": "CONTROL"},
        ]}]}
        got = shots.select_items(sheet, ids="a#SI#1-2,a#CTRL#2")
        self.assertEqual([it["id"] for _, it in got], ["a#SI#1-2", "a#CTRL#2"])
        got = shots.select_items(sheet, rules="WELD_STUCK")
        self.assertEqual([it["id"] for _, it in got], ["a#WELD#0-1"])
        got = shots.select_items(sheet, rules="CONTROL", limit=1)
        self.assertEqual(len(got), 1)


def _write_rotated_pair(path):
    lines = []
    for cx, cy, cz, rot in [(0.0, 0.0, 0.0, 0.0), (0.05, 0.02, 0.01, 0.3)]:
        verts, faces = wc._box((cx, cy, cz), 0.1, rot=rot)
        base = sum(1 for ln in lines if ln.startswith("v ")) + 1
        for v in verts:
            lines.append("v %.6f %.6f %.6f" % v)
        for q in faces:
            lines.append("f " + " ".join(str(base + i - 1) for i in q))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main()