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
        self.asset = asset
        si = next(i for i in asset["items"] if i["rule"] == "SELF_INTERSECT")
        self.sheet_path = self.root / "sheet.json"
        self.sheet_path.write_text(json.dumps({
            "experiment": ls.EXPERIMENT, "version": 4,
            "triangulation_rev": ls.TRIANGULATION_REV, "assets": [asset],
        }, ensure_ascii=False), encoding="utf-8")
        self.shots_dir = self.root / "shots_out"
        self.assertEqual(shots.main([
            "--sheet", str(self.sheet_path), "--out-dir", str(self.shots_dir),
            "--ids", si["id"], "--zoom"]), 0)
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

    def test_scan_gaps_come_from_sheet_even_without_any_screenshots(self):
        self.sheet_path.write_text(json.dumps({"assets": [{"key": "v1", "items": [],
            "buried_scan_checks": [{"code": "BURIED_SHEET", "exec": "UNVERIFIED",
                                    "detail": "#31 非流形"}]}]}), encoding="utf-8")
        self.manifest.write_text(json.dumps({"candidates": [], "buried_scan_gaps": []}),
                                 encoding="utf-8")
        state, _ = wb.load_workbench(self.sheet_path, self.manifest, self.out)
        self.assertEqual(state["candidates"], [])
        self.assertEqual(wb.state_payload(state)["buried_scan_gaps"][0]["details"], ["#31 非流形"])

    def test_unchecked_shell_cannot_be_reviewed_but_can_save_notes(self):
        state, images = wb.load_workbench(self.sheet_path, self.manifest, self.out)
        row = state["candidates"][0]
        row.update(rule="BURIED_SHEET", target_shell_audit={
            "exec": "UNVERIFIED", "reason": "target_self_intersection_evidence"})
        rec = {"id": row["id"], "label": "T", "annotator": "alice",
               "reviewer": "bob", "review_status": "reviewed"}
        response, _ = wb.apply_annotation(state, rec, images)
        self.assertEqual(response, 409)
        response, _ = wb.apply_annotation(state, dict(rec, review_status="needs_recheck"), images)
        self.assertEqual(response, 200)

        loaded = dict(state["annotations"][row["id"]], review_status="reviewed")
        state["annotations"][row["id"]] = loaded
        self.assertEqual(wb.state_payload(state)["counts"]["verified"], 0)
        self.assertEqual(wb.state_payload(state)["candidates"][0]["classification"], "NEEDS_RECHECK")
        row["target_shell_audit"] = {"exec": "OK"}
        loaded["candidate_ref"] = "previous-reference"
        self.assertEqual(wb.state_payload(state)["candidates"][0]["classification"], "UNVERIFIED")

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
        self.assertEqual(cand["identity_state"], "VERIFIED")
        self.assertEqual(cand["classification"], "UNLABELED")
        self.assertIn("local_png", cand["views"])
        self.assertIn("local_a_png", cand["views"])
        self.assertIn("zoom_a_png", cand["views"])
        self.assertIn("zoom_b_png", cand["views"])
        self.assertIn("复核状态筛选", html)
        self.assertIn("A 放大", html)
        code, _ = _request(self.base + "/" + next(iter(cand["views"].values())))
        self.assertEqual(code, 200)
        # 首次保存不传 review_status 默认 pending：保存成功但不进入正式计分
        code, body = _request(self.base + "/api/annotate", {
            "id": cand["id"], "label": "T", "annotator": "alice",
            "basis": "疑似深穿"})
        self.assertEqual(code, 200)
        resp = json.loads(body)
        self.assertEqual(resp["annotation"]["review_status"], "pending")
        self.assertEqual(resp["annotation"]["annotator_label"], "T")
        self.assertEqual(resp["annotation"]["reviewer_label"], "")
        self.assertEqual(resp["classification"], "PENDING")
        self.assertEqual(resp["counts"]["T"], 0)
        self.assertEqual(resp["counts"]["pending"], 1)
        scored = ls.score_alert_items(self.asset["items"],
                                      {cand["id"]: resp["annotation"]})
        self.assertEqual(scored["SELF_INTERSECT"]["T"], 0)
        self.assertIsNone(scored["SELF_INTERSECT"]["precision"])
        # needs_recheck 同样不计分
        code, body = _request(self.base + "/api/annotate", {
            "id": cand["id"], "label": "A", "annotator": "alice",
            "reviewer": "bob", "review_status": "needs_recheck",
            "basis": "合理附件结构"})
        self.assertEqual(code, 200)
        resp = json.loads(body)
        self.assertEqual(resp["classification"], "NEEDS_RECHECK")
        self.assertEqual(resp["annotation"]["annotator_label"], "T")
        self.assertEqual(resp["annotation"]["reviewer_label"], "A")
        self.assertEqual(resp["counts"]["A"], 0)
        self.assertEqual(resp["counts"]["needs_recheck"], 1)
        # 两人判读不一致时禁止直接改为 reviewed（避免复核覆盖首轮标签）
        code, _ = _request(self.base + "/api/annotate", {
            "id": cand["id"], "label": "A", "annotator": "alice",
            "reviewer": "bob", "review_status": "reviewed",
            "basis": "强行复核通过"})
        self.assertEqual(code, 409)
        # 复核人确认与首轮相同标签后才进入 VERIFIED
        code, body = _request(self.base + "/api/annotate", {
            "id": cand["id"], "label": "T", "annotator": "alice",
            "reviewer": "bob", "review_status": "reviewed",
            "basis": "复核确认"})
        self.assertEqual(code, 200)
        resp = json.loads(body)
        self.assertEqual(resp["classification"], "VERIFIED")
        self.assertEqual(resp["counts"]["T"], 1)
        self.assertEqual(resp["counts"]["A"], 0)
        self.assertEqual(resp["counts"]["verified"], 1)
        self.assertEqual(resp["counts"]["unlabeled"], 0)
        self.assertEqual(resp["annotation"]["annotator_label"], "T")
        self.assertEqual(resp["annotation"]["reviewer_label"], "T")
        ann = resp["annotation"]
        self.assertEqual(ann["candidate_ref"], cand["candidate_ref"])
        self.assertEqual(ann["source_mesh_sha256"], cand["source_mesh_sha256"])
        self.assertEqual(ann["candidate_id"], cand["id"])
        self.assertEqual(ann["evidence_grade"], "EXACT")
        self.assertEqual(ann["reviewer"], "bob")
        self.assertEqual(ann["evidence"], list(cand["views"].values()))
        saved = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(saved[cand["id"]]["label"], "T")
        code, body = _request(self.base + "/api/export")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)[cand["id"]]["label"], "T")
        scored = ls.score_alert_items(self.asset["items"], json.loads(body))
        self.assertEqual(scored["SELF_INTERSECT"]["T"], 1)
        self.assertEqual(scored["SELF_INTERSECT"]["precision"], 1.0)
        code, body = _request(self.base + "/api/state")
        state_after = json.loads(body)
        self.assertEqual(state_after["candidates"][0]["classification"], "VERIFIED")
        self.assertEqual(state_after["counts"]["verified"], 1)
        # 重开工作台能载入既有标注，且 label_sheet 能接受该记录
        state2, _ = wb.load_workbench(self.sheet_path, self.manifest, self.out)
        self.assertEqual(state2["annotations"][cand["id"]]["label"], "T")
        payload = ls.annotation_payload(ann, "T")
        for field in ("candidate_ref", "candidate_id", "source_mesh_sha256",
                      "evidence_grade", "reviewer", "annotator_label",
                      "reviewer_label", "basis"):
            self.assertEqual(payload[field], ann[field])

    def test_rejects_invalid_label_unknown_id_and_unsafe_path(self):
        state, _ = wb.load_workbench(self.sheet_path, self.manifest, self.out)
        cid = state["candidates"][0]["id"]
        code, _ = _request(self.base + "/api/annotate", {"id": cid, "label": "X"})
        self.assertEqual(code, 400)
        code, _ = _request(self.base + "/api/annotate", {"id": "nope", "label": "T"})
        self.assertEqual(code, 404)
        code, _ = _request(self.base + "/api/annotate", {
            "id": cid, "label": "T", "annotator": "alice",
            "review_status": "bogus"})
        self.assertEqual(code, 400)
        code, _ = _request(self.base + "/api/annotate", {
            "id": cid, "label": "T"})
        self.assertEqual(code, 400)
        code, _ = _request(self.base + "/api/annotate", {
            "id": cid, "label": "T", "annotator": "alice",
            "review_status": "reviewed"})
        self.assertEqual(code, 400)
        code, _ = _request(self.base + "/api/annotate", {
            "id": cid, "label": "T", "annotator": "alice",
            "reviewer": "alice", "review_status": "reviewed"})
        self.assertEqual(code, 400)
        code, _ = _request(self.base + "/shots/../../etc/passwd")
        self.assertEqual(code, 404)
        # 身份未通过的候选拒绝保存
        state["candidates"][0]["identity_state"] = "UNVERIFIED"
        code, resp = wb.apply_annotation(state, {
            "id": cid, "label": "T", "annotator": "alice",
            "reviewer": "bob", "review_status": "reviewed"}, {})
        self.assertEqual(code, 409)
        self.assertFalse(resp["ok"])

    def test_direct_reviewed_does_not_invent_independent_first_label(self):
        state, images = wb.load_workbench(
            self.sheet_path, self.manifest, self.root / "direct_out.json")
        cid = state["candidates"][0]["id"]
        code, resp = wb.apply_annotation(state, {
            "id": cid, "label": "T", "annotator": "alice",
            "reviewer": "bob", "review_status": "reviewed"}, images)
        self.assertEqual(code, 200)
        self.assertEqual(resp["classification"], "VERIFIED")
        self.assertEqual(resp["annotation"]["annotator_label"], "")
        self.assertEqual(resp["annotation"]["reviewer_label"], "T")

    def test_manifest_sheet_identity_mismatch_marks_rejected_but_keeps_views(self):
        raw_manifest = json.loads(self.manifest.read_text(encoding="utf-8"))
        raw_sheet = json.loads(self.sheet_path.read_text(encoding="utf-8"))
        cid = raw_manifest["candidates"][0]["id"]

        # 1) manifest 与 sheet 的 source_mesh_sha256 冲突
        bad_manifest = json.loads(json.dumps(raw_manifest))
        bad_manifest["candidates"][0]["source_mesh_sha256"] = "0" * 64
        mp = self.shots_dir / "manifest_bad_sha.json"
        mp.write_text(json.dumps(bad_manifest), encoding="utf-8")
        state, images = wb.load_workbench(self.sheet_path, mp, self.root / "out1.json")
        cand = state["candidates"][0]
        self.assertEqual(cand["identity_state"], "IDENTITY_REJECTED")
        self.assertIn("source_mesh_sha256_mismatch", cand["identity_reasons"])
        self.assertIn("local_png", cand["views"])
        self.assertTrue(images)
        code, resp = wb.apply_annotation(state, {
            "id": cid, "label": "T", "annotator": "alice",
            "reviewer": "bob", "review_status": "reviewed"}, images)
        self.assertEqual(code, 409)
        self.assertIn("IDENTITY_REJECTED", resp["error"])
        self.assertFalse((self.root / "out1.json").exists())

        # 2) sheet 的 candidate_ref 与 manifest 冲突
        bad_sheet = json.loads(json.dumps(raw_sheet))
        for item in bad_sheet["assets"][0]["items"]:
            if item["id"] == cid:
                item["candidate_ref"] = "tampered-ref"
        sp = self.root / "sheet_bad_ref.json"
        sp.write_text(json.dumps(bad_sheet), encoding="utf-8")
        state, _ = wb.load_workbench(sp, self.manifest, self.root / "out2.json")
        cand = state["candidates"][0]
        self.assertEqual(cand["identity_state"], "IDENTITY_REJECTED")
        self.assertIn("candidate_ref_mismatch", cand["identity_reasons"])

        # 3) manifest identity_verified=false → UNVERIFIED，仍可查看
        unver = json.loads(json.dumps(raw_manifest))
        unver["candidates"][0]["identity_verified"] = False
        mp2 = self.shots_dir / "manifest_unverified.json"
        mp2.write_text(json.dumps(unver), encoding="utf-8")
        state, images = wb.load_workbench(self.sheet_path, mp2, self.root / "out3.json")
        cand = state["candidates"][0]
        self.assertEqual(cand["identity_state"], "UNVERIFIED")
        self.assertIn("local_png", cand["views"])
        code, _ = wb.apply_annotation(state, {
            "id": cid, "label": "T", "annotator": "alice",
            "reviewer": "bob", "review_status": "reviewed"}, images)
        self.assertEqual(code, 409)


if __name__ == "__main__":
    unittest.main()