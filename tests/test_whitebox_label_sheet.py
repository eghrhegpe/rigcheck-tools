# -*- coding: utf-8 -*-
"""test_whitebox_label_sheet.py — 逐候选证据标注表与精确率计分的契约测试。"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.experiment import whitebox_label_sheet as ls  # noqa: E402
from diagnostics.experiment import whitebox_challenge as wc  # noqa: E402


def _verified(item_id, label, ref=None, **kw):
    rec = {"label": label, "candidate_ref": ref or ("ref-" + item_id),
           "annotator": "alice", "reviewer": "bob",
           "review_status": "reviewed"}
    rec.update(kw)
    return rec


def _box_with_sheet(path):
    lines = []
    for x, y, z in wc.BOX_V:
        lines.append("v %.6f %.6f %.6f" % (x * 0.1, y * 0.1, z * 0.1))
    for q in wc.BOX_F:
        lines.append("f " + " ".join(str(i) for i in q))
    for x, y, z in [(0.03, 0.0, -0.03), (-0.03, 0.0, -0.03),
                    (-0.03, 0.0, 0.03), (0.03, 0.0, 0.03)]:
        lines.append("v %.6f %.6f %.6f" % (x, y, z))
    lines += ["f 9 10 11", "f 9 11 12"]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)


class WhiteboxLabelSheet(unittest.TestCase):
    def test_extract_buried_candidate_has_stable_id_and_geometry(self):
        with tempfile.TemporaryDirectory() as td:
            src = _box_with_sheet(Path(td) / "asset.obj")
            a = ls.extract_asset(src, "report/v1_g1gate.json")
        buried = [it for it in a["items"] if it["rule"] == "BURIED_SHEET"]
        self.assertEqual(len(buried), 1)
        self.assertEqual(ls.buried_scan_gaps({"assets": [a]}), [])
        it = buried[0]
        self.assertTrue(it["id"].startswith("report/v1_g1gate.json#BURIED#"))
        self.assertEqual((it["source_part"], it["target_shell"]), (1, 0))
        self.assertGreater(it["fraction"], 0.9)
        self.assertEqual(it["target_shell_audit"]["exec"], "OK")
        self.assertEqual(len(it["center"]), 3)
        self.assertIsNone(it["label"])
        self.assertEqual(it["evidence_grade"], "APPROX")
        self.assertEqual(len(it["source_mesh_sha256"]), 64)
        ids = [x["id"] for x in a["items"]]
        self.assertEqual(len(ids), len(set(ids)))
        ctrl = [it for it in a["items"] if it["rule"] == "CONTROL"]
        self.assertTrue(all(it["evidence_grade"] == "PART_ONLY" for it in ctrl))
        self.assertEqual(len(ctrl), 2)  # 两个未提醒件全部抽中
        self.assertTrue(all(it["id"].endswith(tuple(f"#CTRL#{i}" for i in (0, 1)))
                            or "#CTRL#" in it["id"] for it in ctrl))
        self.assertEqual(a["control_sampling_fraction"], 1.0)

    def test_zero_buried_rows_keep_current_scan_gap(self):
        from diagnostics.experiment import whitebox_p2_audit as p2

        def blocked(_mesh, checks):
            checks.append({"code": "BURIED_SHEET", "exec": "UNVERIFIED",
                           "detail": "闭壳 #31 非流形，未验证埋入面积"})
            return []

        with tempfile.TemporaryDirectory() as td:
            src = _box_with_sheet(Path(td) / "asset.obj")
            with patch("core.buried_sheet.buried_sheet_rows", side_effect=blocked):
                a = ls.extract_asset(src, self_intersect=False)
        self.assertFalse(any(it["rule"] == "BURIED_SHEET" for it in a["items"]))
        sheet = {"assets": [a, {"asset": "legacy", "items": []}]}
        gap, old = ls.buried_scan_gaps(sheet)
        self.assertEqual(gap["status"], "UNVERIFIED")
        self.assertIn("#31", gap["details"][0])
        self.assertEqual(old["status"], "UNKNOWN")
        audit = p2.build_audit(sheet)
        self.assertEqual(audit["buried_scan_gaps"], [gap, old])
        self.assertEqual(audit["buried_target_coverage"]["candidate_pairs"]["total"], 0)
        self.assertNotIn("BURIED_SHEET", audit["rules"])
        self.assertIn("0 条候选不等于没有埋入", p2.to_markdown(audit))

    def test_no_applicable_pair_keeps_its_own_scan_detail(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(_box_with_sheet(Path(td) / "asset.obj"))
            vertices = 0
            lines = []
            for line in src.read_text().splitlines():
                if line.startswith("v "):
                    vertices += 1
                    if vertices > 8:
                        _, x, y, z = line.split()
                        line = f"v {x} 1.0 {z}"
                lines.append(line)
            src.write_text("\n".join(lines) + "\n")
            asset = ls.extract_asset(src, self_intersect=False)
        self.assertEqual(ls.buried_scan_gaps({"assets": [asset]}), [])
        self.assertIn("无可测", asset["buried_scan_checks"][0]["detail"])
        self.assertFalse(any(it["rule"] == "BURIED_SHEET" for it in asset["items"]))

    def test_buried_read_gap_coexists_with_positive_scan(self):
        asset = {"key": "case", "buried_scan_checks": [
            {"code": "BURIED_SHEET_READ", "exec": "UNVERIFIED", "detail": "#7 不可信"},
            {"code": "BURIED_SHEET", "exec": "OK", "detail": "1 对超线"}]}
        self.assertEqual(ls.buried_scan_gaps({"assets": [asset]})[0]["details"], ["#7 不可信"])
        self.assertEqual(ls.buried_scan_gaps({"assets": [dict(
            asset, buried_scan_checks=asset["buried_scan_checks"][1:])]}), [])

    def test_bad_buried_shell_preserves_readout_but_cannot_score(self):
        err = {"exec": "UNVERIFIED", "reason": "target_self_intersection_evidence",
               "intersection_pairs": 22}
        with tempfile.TemporaryDirectory() as td:
            src = _box_with_sheet(Path(td) / "asset.obj")
            with patch("tools.gate.g1gate._buried_target_audit", return_value=err) as audit:
                asset = ls.extract_asset(src, self_intersect=False)
        item = next(i for i in asset["items"] if i["rule"] == "BURIED_SHEET")
        self.assertGreater(item["fraction"], 0.9)
        self.assertEqual(item["target_shell_audit"], err)
        audit.assert_called_once()
        labels = {item["id"]: _verified(item["id"], "T", ref=item["candidate_ref"])}
        result = ls.score_alert_items([item], labels)["BURIED_SHEET"]
        self.assertEqual((result["T"], result["needs_recheck"], result["precision"]), (0, 1, None))
        legacy = {k: v for k, v in item.items() if k != "target_shell_audit"}
        self.assertEqual(ls.score_alert_items([legacy], labels)["BURIED_SHEET"]["T"], 0)
        clean = dict(item, target_shell_audit={"exec": "OK"})
        self.assertEqual(ls.score_alert_items([clean], labels)["BURIED_SHEET"]["T"], 1)

    def test_buried_target_audit_reuses_target_and_respects_asset_budget(self):
        from core.buried_sheet import BURIED_RECHECK_MAX_PAIRS
        cap = BURIED_RECHECK_MAX_PAIRS
        rows = [(0.98, 100, 0, 3, (0, 0, 0)), (0.99, 101, 0, 3, (0, 0, 0))]
        rows.extend((0.9, i + 100, i, 3, (0, 0, 0)) for i in range(1, cap + 1))
        with (patch("core.buried_sheet._part_tris", return_value=[1, 2, 3, 4]),
              patch("tools.gate.g1gate._buried_target_audit", return_value={"exec": "OK"}) as audit):
            out = ls._audit_buried_targets(rows, (None,) * 5)
        self.assertEqual(audit.call_count, cap)
        self.assertEqual(out[0]["exec"], "OK")
        self.assertEqual(out[cap]["reason"], "target_audit_asset_budget")
        self.assertIn("原始采样 —", ls.buried_readout({"rule": "BURIED_SHEET"}))

    def test_score_labels_computes_precision_and_rejects_bad_label(self):
        items = [
            {"id": "a#PART#0", "rule": "PART_WARN"},
            {"id": "b#PART#1", "rule": "PART_WARN"},
            {"id": "c#PART#2", "rule": "PART_WARN"},
            {"id": "d#BURIED#0-1", "rule": "BURIED_SHEET"},
            {"id": "e#CTRL#9", "rule": "CONTROL"},
        ]
        labels = {"a#PART#0": _verified("a#PART#0", "T"),
                  "b#PART#1": _verified("b#PART#1", "A"),
                  "c#PART#2": _verified("c#PART#2", "?")}
        got = ls.score_alert_items(items, labels)
        self.assertEqual(got["PART_WARN"]["T"], 1)
        self.assertEqual(got["PART_WARN"]["A"], 1)
        self.assertEqual(got["PART_WARN"]["?"], 1)
        self.assertEqual(got["PART_WARN"]["verified"], 3)
        self.assertEqual(got["PART_WARN"]["precision"], 0.5)
        self.assertEqual(got["BURIED_SHEET"]["unlabeled"], 1)
        self.assertIsNone(got["BURIED_SHEET"]["precision"])
        got2 = ls.score_alert_items(items, {"e#CTRL#9": _verified("e#CTRL#9", "T")})
        self.assertEqual(got2["CONTROL"]["missed_defects"], 1)
        self.assertIsNone(got2["CONTROL"]["precision"])
        # 旧字符串标签不再直接计分
        legacy = ls.score_alert_items(items, {"a#PART#0": "T"})
        self.assertEqual(legacy["PART_WARN"]["T"], 0)
        self.assertEqual(legacy["PART_WARN"]["unverified"], 1)
        with self.assertRaises(ValueError):
            ls.score_alert_items(items, {"a#PART#0": {"label": "X"}})

    def test_markdown_contains_candidates_and_summary(self):
        with tempfile.TemporaryDirectory() as td:
            src = _box_with_sheet(Path(td) / "asset.obj")
            a = ls.extract_asset(src, "k")
        doc = {"experiment": ls.EXPERIMENT, "assets": [a],
               "counts": {"assets": 1, "part_alerts": 0,
                          "buried_alerts": sum(1 for x in a["items"] if x["rule"] == "BURIED_SHEET")},
               "label_summary": ls.score_alert_items(a["items"], {})}
        md = ls.to_markdown(doc)
        self.assertIn("BURIED_SHEET", md)
        self.assertIn("#BURIED#", md)
        self.assertIn("精确率", md)

    def test_stratified_control_sampling_records_population_and_is_reproducible(self):
        parts = []
        for i in range(30):
            parts.append({"faces": [8, 40, 100, 400][i % 4],
                          "topo": ["closed", "disc", "tube"][i % 3],
                          "verts": 8})
        unflagged = list(range(30))
        p1, strata1, prob1 = ls.choose_control_parts(parts, unflagged, "k1", seed=11)
        p2, strata2, _ = ls.choose_control_parts(parts, unflagged, "k1", seed=11)
        p3, _, _ = ls.choose_control_parts(parts, unflagged, "k1", seed=12)
        self.assertEqual(p1, p2)
        self.assertNotEqual(p1, p3)
        self.assertAlmostEqual(prob1, 5 / 30 + (1 - 5 / 30) ** 30 / 30)
        self.assertEqual(sum(s["population"] for s in strata1), 30)
        self.assertEqual(sum(s["sample"] for s in strata1), len(p1))
        self.assertEqual(len(strata1), len(strata2))
        self.assertTrue(all(s["sampling_probability"] == round(prob1, 6) for s in strata1))
        self.assertEqual(len(set(p1)), len(p1))
        self.assertTrue(all(0 <= i < 30 for i in p1))

    def test_self_intersect_candidates_have_faces_parts_and_position(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "overlap.obj"
            _write_rotated_pair(src)
            a = ls.extract_asset(src, "overlap_g1gate.json")
        si = [it for it in a["items"] if it["rule"] == "SELF_INTERSECT"]
        self.assertGreaterEqual(len(si), 1)
        self.assertGreaterEqual(a["self_intersect"]["bands"]["deep"], 1)
        for it in si:
            self.assertEqual(len(it["parts"]), 2)
            self.assertEqual(sorted(it["parts"]), [0, 1])
            self.assertEqual(it["band"], "deep")
            self.assertGreaterEqual(it["pen_mm"], 20.0)
            self.assertIsNotNone(it["position"])
            self.assertIsInstance(it["face_a"], int)
            self.assertIsInstance(it["face_b"], int)
            self.assertIsNone(it["label"])
            self.assertEqual(it["part_a"]["part"], it["parts"][0])
            self.assertEqual(it["triangulation_rev"], ls.TRIANGULATION_REV)
            self.assertEqual(len(it["face_a_vertex_ids"]), 3)
            self.assertEqual(len(it["face_b_vertex_ids"]), 3)
            self.assertEqual(len(it["face_a_geometry_sha256"]), 64)
            self.assertEqual(it["evidence_grade"], "EXACT")
            self.assertEqual(it["source_mesh_sha256"], a["source_mesh_sha256"])
        self.assertEqual(a["source_mesh_sha256"], a["face_order"]["source_sha256"])
        ids = [it["id"] for it in a["items"]]
        self.assertEqual(len(ids), len(set(ids)))

    def test_archived_faces_require_completed_same_source_and_order(self):
        from tools.geometry import self_intersect

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "pair.obj"
            _write_rotated_pair(src)
            original = ls.extract_asset(src)
            proof = original["face_order"]
            row = {"code": "SELF_INTERSECT", "exec": "OK", "level": "BLOCKED",
                   "face_order": proof, "evidence": [
                       {"type": "TRANSVERSE", "face_a": 0, "face_b": 12, "pen_depth": .03}]}
            rep = root / "pair_g1gate.json"

            def fallback(checks):
                rep.write_text(json.dumps({"checks": checks, "src_sha": proof["source_sha256"][:16]}))
                with patch.object(self_intersect, "check_file", return_value={"status": "UNVERIFIED"}):
                    asset = ls.extract_asset(src, rep)
                return [i for i in asset["items"] if i["rule"] == "SELF_INTERSECT"]

            self.assertEqual(len(fallback([row])), 1)
            for bad in (dict(row, exec="SKIPPED"), dict(row, face_order=None),
                        dict(row, face_order=dict(proof, indices_sha256="0" * 64))):
                self.assertEqual(fallback([bad]), [])
            self.assertEqual(fallback([row, row]), [])
            src.write_text(src.read_text() + "# different source bytes\n")
            self.assertEqual(fallback([row]), [])

    def test_labels_only_score_when_candidate_reference_matches(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "one.obj"
            _write_boxes(src, [(0.0, 0.0, 0.0)])
            report = root / "old/v1/box_g1gate.json"
            report.parent.mkdir(parents=True)
            report.write_text(json.dumps({"file": src.name, "verdict": "PASS"}))

            def build(labels=None):
                return ls.build_sheet(root / "old", root, labels, self_intersect=False)

            old = next(i for i in build()["assets"][0]["items"] if i["rule"] == "CONTROL")
            record = {old["id"]: {
                "candidate_ref": old["candidate_ref"], "label": "T",
                "annotator": "alice", "reviewer": "bob",
                "review_status": "reviewed"}}
            self.assertEqual(build(record)["label_summary"]["CONTROL"]["T"], 1)
            self.assertEqual(build({old["id"]: "T"})["counts"]["unverified_labels"], 1)
            pending = {old["id"]: dict(record[old["id"]], review_status="pending")}
            pending_doc = build(pending)
            self.assertEqual(pending_doc["label_summary"]["CONTROL"]["T"], 0)
            self.assertEqual(pending_doc["label_summary"]["CONTROL"]["pending"], 1)
            self.assertIsNone(pending_doc["label_summary"]["CONTROL"]["estimated_missed_parts"])
            full = {old["id"]: {"candidate_ref": old["candidate_ref"],
                                "candidate_id": old["id"],
                                "source_mesh_sha256": old["source_mesh_sha256"],
                                "evidence_grade": "PART_ONLY", "label": "A",
                                "annotator": "alice", "reviewer": "bob",
                                "review_status": "reviewed"}}
            full_doc = build(full)
            ann = next(i for i in full_doc["assets"][0]["items"]
                       if i["id"] == old["id"])["annotation"]
            self.assertEqual(ann["candidate_id"], old["id"])
            self.assertEqual(ann["source_mesh_sha256"], old["source_mesh_sha256"])
            self.assertEqual(ann["evidence_grade"], "PART_ONLY")
            wrong_sha = {old["id"]: dict(full[old["id"]], source_mesh_sha256="0" * 64)}
            bad_doc = build(wrong_sha)
            self.assertEqual(bad_doc["counts"]["unverified_labels"], 1)
            self.assertEqual(bad_doc["label_summary"]["CONTROL"]["A"], 0)
            wrong_id = {old["id"]: dict(full[old["id"]], candidate_id="other#CTRL#99")}
            self.assertEqual(build(wrong_id)["counts"]["unverified_labels"], 1)
            lines = src.read_text().splitlines()
            src.write_text("\n".join(lines[:8] + list(reversed(lines[8:]))) + "\n")
            after = build(record)
            new = next(i for i in after["assets"][0]["items"] if i["rule"] == "CONTROL")
            self.assertEqual(old["id"], new["id"])
            self.assertNotEqual(old["candidate_ref"], new["candidate_ref"])
            self.assertEqual(after["counts"]["unverified_labels"], 1)
            self.assertIsNone(new["label"])
            self.assertIsNone(after["label_summary"]["CONTROL"]["estimated_missed_parts"])

    def test_weld_stuck_seam_pairs_and_far_control(self):
        with tempfile.TemporaryDirectory() as td:
            rep = Path(td) / "rep.json"
            rep.write_text('{"checks":[{"code":"WELD_STUCK","level":"BLOCKED","detail":"x"}]}',
                           encoding="utf-8")
            near = Path(td) / "near.obj"
            _write_boxes(near, [(0.0, 0.0, 0.0), (0.1003, 0.0, 0.0)], edge=0.1)
            a_near = ls.extract_asset(near, rep)
            far = Path(td) / "far.obj"
            _write_boxes(far, [(0.0, 0.0, 0.0), (0.105, 0.0, 0.0)], edge=0.1)
            a_far = ls.extract_asset(far, rep)
        weld = [it for it in a_near["items"] if it["rule"] == "WELD_STUCK"]
        self.assertEqual(len(weld), 1)
        it = weld[0]
        self.assertEqual((it["part_a"], it["part_b"]), (0, 1))
        self.assertGreater(it["gap_mm"], 0.2)
        self.assertLessEqual(it["gap_mm"], 0.5)
        self.assertEqual(len(it["position"]), 3)
        self.assertIsNone(it["label"])
        self.assertEqual(a_near["weld_stuck"]["components_before"], 2)
        self.assertEqual(a_near["weld_stuck"]["components_after_0p5mm"], 1)
        self.assertTrue(a_near["weld_stuck"]["triggered"])
        self.assertEqual([x for x in a_far["items"] if x["rule"] == "WELD_STUCK"], [])
        self.assertEqual(a_far["weld_stuck"]["seam_pairs"], 0)
        self.assertEqual(a_far["weld_stuck"]["components_after_0p5mm"], 2)

    def test_current_weld_report_controls_candidates_only_for_same_source(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "two_boxes.obj"
            _write_boxes(src, [(0.0, 0.0, 0.0), (0.1003, 0.0, 0.0)])
            sha = ls._ph.sha256_of(src, short=16)
            old_rep = root / "old/v1/box_g1gate.json"
            new_rep = root / "new/v1/box_g1gate.json"
            for rep in (old_rep, new_rep):
                rep.parent.mkdir(parents=True)

            def write(rep, code, level, digest=sha, execution="OK"):
                rep.write_text(json.dumps({"file": src.name, "src_sha": digest,
                                           "verdict": level, "checks": [
                    {"code": code, "level": level, "exec": execution}]}),
                    encoding="utf-8")

            def build():
                return ls.build_sheet(root / "old", root, self_intersect=False,
                                      current_reports_dir=root / "new")["assets"][0]

            write(old_rep, "WELD_OK", "PASS")
            write(new_rep, "WELD_STUCK", "BLOCKED")
            asset = build()
            project = [it for it in asset["items"] if it["rule"] == "WELD_STUCK"]
            self.assertEqual(len(project), 1)
            self.assertEqual(asset["report_verdict"], "PASS")
            self.assertEqual(project[0]["current_verdict"], "BLOCKED")
            self.assertEqual(asset["weld_stuck"]["report_source"], "current")
            self.assertEqual(project[0]["id"], f"{old_rep}#WELD#0-1")
            duplicate = new_rep.parent.parent / "v2/box_g1gate.json"
            duplicate.parent.mkdir()
            duplicate.write_bytes(new_rep.read_bytes())
            self.assertEqual(build()["weld_stuck"]["reason"], "duplicate_report")
            duplicate.unlink()

            write(old_rep, "WELD_STUCK", "BLOCKED")
            write(new_rep, "WELD_OK", "PASS")
            self.assertIs(build()["weld_stuck"]["triggered"], False)
            write(new_rep, "WELD_STUCK", "BLOCKED", "0" * 16)
            asset = build()
            self.assertIsNone(asset["current_verdict"])
            self.assertEqual(asset["weld_stuck"]["status"], "UNVERIFIED")
            self.assertFalse(any(it["rule"] == "WELD_STUCK" for it in asset["items"]))

            write(new_rep, "WELD_STUCK", "BLOCKED", execution="UNVERIFIED")
            self.assertEqual(build()["weld_stuck"]["status"], "UNVERIFIED")
            new_rep.unlink()
            self.assertEqual(build()["weld_stuck"]["status"], "UNVERIFIED")

    def test_control_fallback_guarantees_one_pick_and_adjusts_probability(self):
        parts = [{"faces": 40, "topo": "closed", "verts": 8} for _ in range(100)]
        unflagged = list(range(100))
        seen_fallback = False
        for seed in range(80):
            picks, strata, prob = ls.choose_control_parts(
                parts, unflagged, "k", seed=seed, budget=1)
            self.assertGreaterEqual(len(picks), 1)
            expected = 0.01 + (0.99 ** 100) / 100.0
            self.assertAlmostEqual(prob, expected)
            if any(s.get("fallback_draw") for s in strata):
                seen_fallback = True
                self.assertEqual(len(picks), 1)
                self.assertAlmostEqual(strata[0]["sampling_probability"],
                                       round(expected, 6))
        self.assertTrue(seen_fallback)

    def test_weighted_missed_parts_and_no_cross_unit_recall(self):
        items = [
            {"id": "a#PART#0", "rule": "PART_WARN"},
            {"id": "b#PART#1", "rule": "PART_WARN"},
            {"id": "c#CTRL#1", "rule": "CONTROL", "sampling_probability": 0.25},
            {"id": "c#CTRL#2", "rule": "CONTROL", "sampling_probability": 0.25},
        ]
        labels = {"a#PART#0": _verified("a#PART#0", "T"),
                  "b#PART#1": _verified("b#PART#1", "T"),
                  "c#CTRL#1": _verified("c#CTRL#1", "T")}
        got = ls.score_alert_items(items, labels)
        self.assertEqual(got["CONTROL"]["stat_unit"], "part")
        self.assertEqual(got["CONTROL"]["missed_parts"], 1)
        self.assertIsNone(got["CONTROL"]["estimated_missed_parts"])
        labels["c#CTRL#2"] = _verified("c#CTRL#2", "?")
        self.assertIsNone(ls.score_alert_items(items, labels)["CONTROL"]["estimated_missed_parts"])
        labels["c#CTRL#2"] = _verified("c#CTRL#2", "A")
        self.assertAlmostEqual(ls.score_alert_items(items, labels)["CONTROL"]["estimated_missed_parts"], 4.0)
        labels["c#CTRL#1"] = _verified("c#CTRL#1", "A")
        self.assertEqual(ls.score_alert_items(items, labels)["CONTROL"]["estimated_missed_parts"], 0.0)
        self.assertNotIn("recall_estimate", got["CONTROL"])
        self.assertIsNone(got["CONTROL"]["overall_recall_estimate"])
        self.assertEqual(got["PART_WARN"]["stat_unit"], "part")
        self.assertAlmostEqual(got["PART_WARN"]["precision"], 1.0)
        missing_p = ls.score_alert_items(
            [{"id": "c#CTRL#1", "rule": "CONTROL"}, {"id": "a#PART#0", "rule": "PART_WARN"}],
            {"c#CTRL#1": _verified("c#CTRL#1", "T"),
             "a#PART#0": _verified("a#PART#0", "T")})
        self.assertIsNone(missing_p["CONTROL"]["estimated_missed_parts"])
        self.assertIsNone(missing_p["CONTROL"]["overall_recall_estimate"])

    def test_annotation_record_fields_and_report_verdicts(self):
        with tempfile.TemporaryDirectory() as td:
            src = Path(td) / "box.obj"
            _write_boxes(src, [(0.0, 0.0, 0.0)], edge=0.1)
            old = {"file": "box.obj", "verdict": "BLOCKED", "checks": [
                {"code": "SELF_INTERSECT", "level": "BLOCKED", "exec": "OK", "detail": "x"}]}
            new = {"file": "box.obj", "verdict": "PASS_WITH_LIMITS", "checks": [
                {"code": "SELF_INTERSECT", "level": "PASS_WITH_LIMITS", "exec": "OK", "detail": "y"}]}
            rep = Path(td) / "old_g1gate.json"
            rep.write_text(json.dumps(old), encoding="utf-8")
            a = ls.extract_asset(src, rep, self_intersect=False)
            ls.annotate_report_fields(a["items"], old, new)
            self.assertEqual(a["items"][0]["report_verdict"], "BLOCKED")
            self.assertEqual(a["items"][0]["current_verdict"], "PASS_WITH_LIMITS")
            self.assertFalse(a["items"][0]["report_consistent"])
            rec = {"label": "A", "candidate_ref": "ref-x", "annotator": "alice",
                   "reviewer": "bob", "review_status": "reviewed",
                   "reviewed_at": "2026-12-21T10:00:00+08:00",
                   "evidence": ["shots/a.png"], "basis": "合理附件"}
            items = [{"id": "x#CONTROL#0", "rule": "CONTROL", "sampling_probability": 0.5}]
            got = ls.score_alert_items(items, {"x#CONTROL#0": rec})
            self.assertEqual(got["CONTROL"]["A"], 1)
            self.assertEqual(got["CONTROL"]["verified"], 1)
            rec.update({"annotator_label": "A", "reviewer_label": "A"})
            payload = ls.annotation_payload(rec, "A")
            self.assertEqual(payload["annotator"], "alice")
            self.assertEqual(payload["reviewer"], "bob")
            self.assertEqual(payload["annotator_label"], "A")
            self.assertEqual(payload["reviewer_label"], "A")
            self.assertEqual(payload["evidence"], ["shots/a.png"])
            with self.assertRaises(ValueError):
                ls.score_alert_items(items, {"x#CONTROL#0": {"label": "X"}})


    def test_classify_annotation_double_review_contract(self):
        base = {"label": "T", "candidate_ref": "ref-1", "annotator": "alice",
                "reviewer": "bob", "review_status": "reviewed"}
        self.assertEqual(ls.classify_annotation(base), "VERIFIED")
        self.assertEqual(ls.classify_annotation(dict(base, review_status="pending")), "PENDING")
        self.assertEqual(ls.classify_annotation(dict(base, review_status="needs_recheck")),
                         "NEEDS_RECHECK")
        self.assertEqual(ls.classify_annotation(dict(base, review_status=None)), "PENDING")
        self.assertEqual(ls.classify_annotation(dict(base, reviewer="")), "UNVERIFIED")
        self.assertEqual(ls.classify_annotation(dict(base, annotator="")), "UNVERIFIED")
        self.assertEqual(ls.classify_annotation(dict(base, reviewer="Alice")), "UNVERIFIED")
        self.assertEqual(ls.classify_annotation(dict(base, candidate_ref="")), "UNVERIFIED")
        self.assertEqual(ls.classify_annotation({}), "PENDING")
        self.assertEqual(ls.classify_annotation("T"), "UNVERIFIED")
        self.assertEqual(ls.classify_annotation(None), "UNVERIFIED")

    def test_pending_and_needs_recheck_never_enter_precision_or_ht(self):
        items = [
            {"id": "p#PART#1", "rule": "PART_WARN"},
            {"id": "p#PART#2", "rule": "PART_WARN"},
            {"id": "c#CTRL#1", "rule": "CONTROL", "sampling_probability": 0.25},
            {"id": "c#CTRL#2", "rule": "CONTROL", "sampling_probability": 0.25},
        ]
        # pending T + verified A：T 不计入，精确率只由 verified A 决定
        labels = {"p#PART#1": _verified("p#PART#1", "T", review_status="pending"),
                  "p#PART#2": _verified("p#PART#2", "A"),
                  "c#CTRL#1": _verified("c#CTRL#1", "T"),
                  "c#CTRL#2": _verified("c#CTRL#2", "T", review_status="pending")}
        got = ls.score_alert_items(items, labels)
        self.assertEqual(got["PART_WARN"]["T"], 0)
        self.assertEqual(got["PART_WARN"]["A"], 1)
        self.assertEqual(got["PART_WARN"]["pending"], 1)
        self.assertEqual(got["PART_WARN"]["precision"], 0.0)
        self.assertEqual(got["CONTROL"]["T"], 1)
        self.assertEqual(got["CONTROL"]["pending"], 1)
        self.assertEqual(got["CONTROL"]["missed_parts"], 1)
        self.assertIsNone(got["CONTROL"]["estimated_missed_parts"])
        # needs_recheck / 缺 reviewer / 同人复核 / 缺 candidate_ref 均不进入 HT
        for bad in (dict(review_status="needs_recheck"),
                    dict(reviewer=""), dict(reviewer="alice"),
                    dict(candidate_ref="")):
            labels["c#CTRL#2"] = _verified("c#CTRL#2", "T", **bad)
            bad_got = ls.score_alert_items(items, labels)
            self.assertEqual(bad_got["CONTROL"]["T"], 1, bad)
            self.assertIsNone(bad_got["CONTROL"]["estimated_missed_parts"], bad)
        # 双人复核齐全后才发布 HT：两个 verified T × (1/0.25) = 8
        labels["c#CTRL#2"] = _verified("c#CTRL#2", "T")
        full = ls.score_alert_items(items, labels)
        self.assertEqual(full["CONTROL"]["T"], 2)
        self.assertAlmostEqual(full["CONTROL"]["estimated_missed_parts"], 8.0)
        # 已复核 ? 仍阻止 HT（证据不足）
        labels["c#CTRL#2"] = _verified("c#CTRL#2", "?")
        self.assertIsNone(ls.score_alert_items(items, labels)["CONTROL"]["estimated_missed_parts"])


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


def _write_boxes(path, centers, edge=0.1):
    h = edge / 2.0
    lines = []
    for cx, cy, cz in centers:
        base = sum(1 for ln in lines if ln.startswith("v ")) + 1
        for x, y, z in wc.BOX_V:
            lines.append("v %.6f %.6f %.6f" % (cx + x * h, cy + y * h, cz + z * h))
        for q in wc.BOX_F:
            lines.append("f " + " ".join(str(base + i - 1) for i in q))
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main(verbosity=2)