# -*- coding: utf-8 -*-
"""test_whitebox_label_workbench.py — 人工标注工作台 API 与导出兼容契约测试。"""
from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.experiment import whitebox_candidate_shots as shots  # noqa: E402
from diagnostics.experiment import whitebox_challenge as wc  # noqa: E402
from diagnostics.experiment import whitebox_label_sheet as ls  # noqa: E402
from diagnostics.experiment import whitebox_label_workbench as wb  # noqa: E402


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


def _request(url, payload=None):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    req = Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=10) as resp:
            return resp.status, resp.read()
    except HTTPError as exc:
        return exc.code, exc.read()


class WhiteboxLabelWorkbench(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = Path(self._td.name)
        obj = self.root / "pair.obj"
        _write_rotated_pair(obj)
        asset = ls.extract_asset(obj, self_intersect=True)
        si = next(i for i in asset["items"] if i["rule"] == "SELF_INTERSECT")
        self.sheet_path = self.root / "sheet.json"
        self.sheet_path.write_text(json.dumps({
            "experiment": ls.EXPERIMENT, "version": 4,
            "triangulation_rev": ls.TRIANGULATION_REV, "assets": [asset],
        }, ensure_ascii=False), encoding="utf-8")
        self.shots_dir = self.root / "shots_out"
        self.assertEqual(shots.main([
            "--sheet", str(self.sheet_path), "--out-dir", str(self.shots_dir),
            "--ids", si["id"]]), 0)
        self.manifest = self.shots_dir / "manifest.json"
        self.out = self.root / "annotations.json"
        self.server = wb.create_server(self.sheet_path, self.manifest, self.out, port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%d" % self.port

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self._td.cleanup()

    def test_state_page_and_annotate_export_roundtrip(self):
        code, body = _request(self.base + "/")
        self.assertEqual(code, 200)
        html = body.decode("utf-8")
        self.assertIn("白模候选人工标注工作台", html)
        self.assertNotIn("<script src=", html)
        code, body = _request(self.base + "/api/state")
        self.assertEqual(code, 200)
        state = json.loads(body)
        self.assertEqual(state["counts"]["total"], 1)
        cand = state["candidates"][0]
        self.assertTrue(cand["candidate_ref"])
        self.assertEqual(len(cand["source_mesh_sha256"]), 64)
        self.assertIn("local_png", cand["views"])
        self.assertIn("local_a_png", cand["views"])
        code, _ = _request(self.base + "/" + next(iter(cand["views"].values())))
        self.assertEqual(code, 200)
        code, body = _request(self.base + "/api/annotate", {
            "id": cand["id"], "label": "A", "annotator": "alice",
            "reviewer": "bob", "review_status": "needs_recheck",
            "basis": "合理附件结构"})
        self.assertEqual(code, 200)
        resp = json.loads(body)
        self.assertEqual(resp["counts"]["A"], 1)
        self.assertEqual(resp["counts"]["unlabeled"], 0)
        ann = resp["annotation"]
        self.assertEqual(ann["candidate_ref"], cand["candidate_ref"])
        self.assertEqual(ann["source_mesh_sha256"], cand["source_mesh_sha256"])
        self.assertEqual(ann["candidate_id"], cand["id"])
        self.assertEqual(ann["evidence_grade"], "EXACT")
        self.assertEqual(ann["reviewer"], "bob")
        self.assertEqual(ann["evidence"], list(cand["views"].values()))
        saved = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(saved[cand["id"]]["label"], "A")
        code, body = _request(self.base + "/api/export")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)[cand["id"]]["label"], "A")
        # 重开工作台能载入既有标注，且 label_sheet 能接受该记录
        state2, _ = wb.load_workbench(self.sheet_path, self.manifest, self.out)
        self.assertEqual(state2["annotations"][cand["id"]]["label"], "A")
        payload = ls.annotation_payload(ann, "A")
        for field in ("candidate_ref", "candidate_id", "source_mesh_sha256",
                      "evidence_grade", "reviewer", "basis"):
            self.assertEqual(payload[field], ann[field])

    def test_rejects_invalid_label_unknown_id_and_unsafe_path(self):
        state, _ = wb.load_workbench(self.sheet_path, self.manifest, self.out)
        cid = state["candidates"][0]["id"]
        code, _ = _request(self.base + "/api/annotate", {"id": cid, "label": "X"})
        self.assertEqual(code, 400)
        code, _ = _request(self.base + "/api/annotate", {"id": "nope", "label": "T"})
        self.assertEqual(code, 404)
        code, _ = _request(self.base + "/api/annotate", {
            "id": cid, "label": "T", "review_status": "bogus"})
        self.assertEqual(code, 400)
        code, _ = _request(self.base + "/shots/../../etc/passwd")
        self.assertEqual(code, 404)
        # 未绑定身份的候选拒绝保存
        state["candidates"][0]["candidate_ref"] = None
        code, resp = wb.apply_annotation(state, {"id": cid, "label": "T"}, {})
        self.assertEqual(code, 409)
        self.assertFalse(resp["ok"])


if __name__ == "__main__":
    unittest.main()