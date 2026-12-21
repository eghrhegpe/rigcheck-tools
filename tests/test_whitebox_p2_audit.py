# -*- coding: utf-8 -*-
"""test_whitebox_p2_audit.py — P2 真值边界、双人一致性、分层召回与主动抽样契约测试。"""
from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.experiment import whitebox_p2_audit as p2  # noqa: E402

SHA = "a" * 64


def _item(rule, cid, **kw):
    base = {
        "id": "asset_g1gate.json#" + cid,
        "rule": rule,
        "candidate_ref": "ref-" + cid,
        "source_mesh_sha256": SHA,
        "evidence_grade": "PART_ONLY",
        "label": None,
    }
    base.update(kw)
    return base


def _sheet():
    items = [
        _item("PART_WARN", "PART#0", part=0, topo="multi", severity="WARN",
              reason="碎件（multi 且洞占比>50%）", hole_ratio=0.50, faces=100),
        _item("PART_WARN", "PART#1", part=1, topo="multi", severity="WARN",
              reason="翻转9条", hole_ratio=0.10, faces=80),
        _item("PART_WARN", "PART#2", part=2, topo="disc", severity="WARN",
              reason="翻转3条", hole_ratio=0.20, faces=60),
        _item("PART_WARN", "PART#3", part=3, topo="closed", severity="WARN",
              reason="其它读数", hole_ratio=0.0, faces=40),
        _item("CONTROL", "CTRL#0", part=10, topo="disc", sampling_probability=0.5,
              stratum={"size_bucket": "medium", "topo": "disc"}),
        _item("CONTROL", "CTRL#1", part=11, topo="disc", sampling_probability=0.5,
              stratum={"size_bucket": "medium", "topo": "disc"}),
        _item("CONTROL", "CTRL#2", part=12, topo="disc", sampling_probability=0.5,
              stratum={"size_bucket": "medium", "topo": "disc"}),
        _item("BURIED_SHEET", "BURIED#0-1", fraction=0.051, evidence_grade="APPROX"),
        _item("BURIED_SHEET", "BURIED#2-3", fraction=0.35, evidence_grade="APPROX"),
        _item("SELF_INTERSECT", "SI#0-1", face_a=0, face_b=1,
              type="TRANSVERSE", band="deep", pen_mm=20.1, out_mm=0.2,
              evidence_grade="EXACT"),
        _item("SELF_INTERSECT", "SI#2-3", face_a=2, face_b=3,
              type="TRANSVERSE", band="mid", pen_mm=12.0, out_mm=0.2,
              evidence_grade="EXACT"),
        _item("SELF_INTERSECT", "SI#4-5", face_a=4, face_b=5,
              type="EDGE_PIERCE", band="deep", pen_mm=40.0, out_mm=0.2,
              evidence_grade="EXACT"),
        _item("WELD_STUCK", "WELD#0-1", part_a=0, part_b=1, gap_mm=0.49,
              evidence_grade="APPROX"),
        _item("WELD_STUCK", "WELD#2-3", part_a=2, part_b=3, gap_mm=0.10,
              evidence_grade="APPROX"),
    ]
    return {"assets": [{"key": "asset_g1gate.json", "asset": "asset.obj",
                        "source_mesh_sha256": SHA, "items": items}]}


def _items_by_cid(sheet):
    return {it["id"].split("#", 1)[1]: it
            for a in sheet["assets"] for it in a["items"]}


def _rec(item, label, **kw):
    rec = {
        "label": label,
        "candidate_ref": item["candidate_ref"],
        "candidate_id": item["id"],
        "source_mesh_sha256": item["source_mesh_sha256"],
        "annotator": "alice",
        "reviewer": "bob",
        "review_status": "reviewed",
    }
    rec.update(kw)
    return rec


class WhiteboxP2Audit(unittest.TestCase):
    def test_buried_target_coverage_is_separate_from_labels(self):
        def row(cid, target, fraction, audit=None):
            return _item("BURIED_SHEET", cid, target_shell=target, fraction=fraction,
                         target_shell_audit=audit)

        ok = {"exec": "OK"}
        skipped = {"exec": "UNVERIFIED", "reason": "target_audit_asset_budget"}
        failed = {"exec": "UNVERIFIED", "reason": "target_self_intersection_evidence"}
        a = row("a", 21, 0.05, ok)
        sheet = {"assets": [
            {"key": "A", "items": [a, row("b", 21, 0.30, ok),
                                   row("c", 22, 0.0999, skipped),
                                   row("d", None, float("nan"))]},
            {"key": "B", "items": [row("e", 21, 0.10, failed), row("f", 22, 0.11),
                                   row("g", 23, 0.29, ok), row("h", 23, 0.25, failed)]},
        ]}
        doc = p2.build_audit(sheet, active_limit=0)
        cov = doc["buried_target_coverage"]
        self.assertEqual(cov["candidate_pairs"], {"total": 8, "passed": 3, "conclusive": 5,
                                              "anomaly": 2, "inconclusive": 3, "reasons": {
            "target_audit_asset_budget": 1, "target_audit_missing": 2,
            "target_self_intersection_evidence": 2}})
        self.assertEqual(cov["referenced_shells"], {"total": 5, "passed": 1, "conclusive": 2,
                                                "anomaly": 1, "inconclusive": 3, "reasons": {
            "target_audit_asset_budget": 1, "target_audit_missing": 1,
            "target_self_intersection_evidence": 1, "conflicting_shell_audit": 1}})
        self.assertEqual(cov["candidates_without_shell_id"], 1)
        self.assertEqual(cov["bands"]["below_10pct"]["candidate_pairs"]["total"], 2)
        self.assertEqual(cov["bands"]["below_10pct"]["referenced_shells"]["passed"], 0)
        self.assertEqual(cov["bands"]["at_least_30pct"]["referenced_shells"]["passed"], 1)
        self.assertEqual(cov["bands"]["unknown"]["candidate_pairs"]["total"], 1)
        self.assertEqual(cov, p2.build_audit(sheet, {a["id"]: _rec(a, "A")},
                                             active_limit=0)["buried_target_coverage"])
        self.assertIsNone(doc["rules"]["BURIED_SHEET"]["precision"])
        self.assertIn("不代表全资产", p2.to_markdown(doc))

    def test_buried_coverage_distinguishes_conclusions_from_legacy_and_budget(self):
        def row(cid, frac, target, reason):
            audit = (None if reason == "missing" else
                     {"exec": "UNVERIFIED", "reason": reason} if reason else {"exec": "OK"})
            return _item("BURIED_SHEET", cid, fraction=frac, target_shell=target,
                         target_shell_audit=audit)

        anomaly = "target_self_intersection_evidence"
        bad_identity = row("wrong-src", .8, 5, None)
        bad_identity["source_mesh_sha256"] = "b" * 64
        sheet = {"assets": [{"key": "A", "source_mesh_sha256": SHA, "items": [
            row("anomaly", .08, 1, anomaly), row("no-scan", .19, 2, "target_triangle_limit"),
            row("legacy", .9, 3, "missing"), row("incomplete", .6, 4, "target_audit_budget"),
            bad_identity,
        ]}]}
        doc = p2.build_audit(sheet)
        cov = doc["buried_target_coverage"]
        self.assertEqual(cov["candidate_pairs"]["reasons"]["target_shell_identity_mismatch"], 1)
        self.assertEqual(cov["referenced_shells"]["total"], 4)
        for side in ("candidate_pairs", "referenced_shells"):
            low = cov["bands"]["below_10pct"][side]
            self.assertEqual((low["conclusive"], low["passed"], low["anomaly"]), (1, 0, 1))
            self.assertEqual(cov["bands"]["at_least_30pct"][side]["conclusive"], 0)
            overall = cov[side]
            self.assertEqual(overall["conclusive"] + overall["inconclusive"], overall["total"])
            self.assertEqual(sum(b[side]["inconclusive"] for b in cov["bands"].values()),
                             overall["inconclusive"])
        md = p2.to_markdown(doc)
        self.assertIn("有结论 1/1；通过 0；异常 1；无结论 0", md)
        self.assertIn("有结论 0/1；通过 0；异常 0；无结论 1", md)
        self.assertIn("并不表示已穷尽扫描", md)

    def test_buried_coverage_does_not_count_unidentified_or_malformed_results(self):
        a = _item("BURIED_SHEET", "legacy-ok", target_shell=2,
                  source_mesh_sha256=None, target_shell_audit={"exec": "OK"})
        b = _item("BURIED_SHEET", "bad-reason", target_shell=3,
                  target_shell_audit={"exec": "UNVERIFIED", "reason": ["old"]})
        cov = p2.build_audit({"assets": [{"items": [a, b]}]})["buried_target_coverage"]
        self.assertEqual(cov["referenced_shells"]["total"], 1)
        self.assertEqual(cov["candidate_pairs"]["conclusive"], 0)
        self.assertEqual(cov["candidate_pairs"]["reasons"], {
            "target_shell_identity_missing": 1, "target_audit_incomplete": 1})

    def test_no_buried_coverage_does_not_imply_complete_audit(self):
        doc = p2.build_audit({"assets": []})
        self.assertEqual(doc["buried_target_coverage"]["referenced_shells"]["total"], 0)
        self.assertIn("不适用", p2.to_markdown(doc))

    def test_unchecked_target_cannot_enter_p2_precision(self):
        item = _item("BURIED_SHEET", "bad-shell", fraction=0.99,
                     target_shell_audit={"exec": "UNVERIFIED",
                                         "reason": "target_self_intersection_evidence"})
        row = {"item": item, "asset_sha": item.get("source_mesh_sha256")}
        rec = _rec(item, "A")
        self.assertEqual(p2._bind_state(row, rec),
                         ("NEEDS_RECHECK", "target_self_intersection_evidence"))

    def test_zero_truth_withholds_metrics_and_builds_deterministic_active_queue(self):
        sheet = _sheet()
        doc = p2.build_audit(sheet, {}, active_limit=4, seed="fixed")
        self.assertEqual(doc["frame"]["candidates"], 14)
        self.assertEqual(doc["frame"]["verified"], 0)
        self.assertEqual(doc["frame"]["unlabeled"], 14)
        self.assertFalse(doc["frame"]["official_metrics_ready"])
        for rule, rec in doc["rules"].items():
            self.assertIsNone(rec["precision"], rule)
            self.assertIsNone(rec["observed_precision"], rule)
        self.assertIsNone(doc["category_recall"]["part"]["value"])
        self.assertEqual(doc["agreement"]["overall"]["paired"], 0)
        self.assertIsNone(doc["agreement"]["overall"]["kappa"])
        self.assertEqual(doc["error_attribution"], [])
        act = doc["active_sampling"]
        self.assertEqual(act["queued"], 11)  # 14 - 3 CONTROL
        self.assertEqual(len(act["selected"]), 4)
        self.assertTrue(all("CONTROL" not in c["id"] for c in act["selected"]))
        self.assertTrue(all(c["candidate_ref"] and c["reasons"]
                            for c in act["selected"]))
        priorities = [c["priority"] for c in act["selected"]]
        self.assertEqual(priorities, sorted(priorities, reverse=True))
        self.assertEqual(act["control_sampling"]["total"], 3)
        self.assertIn("整套", act["control_sampling"]["note"])
        again = p2.build_audit(sheet, {}, active_limit=4, seed="fixed")
        self.assertEqual([c["id"] for c in act["selected"]],
                         [c["id"] for c in again["active_sampling"]["selected"]])
        md = p2.to_markdown(doc)
        self.assertIn("暂不发布", md)
        self.assertIn("主动抽样", md)
        self.assertIn("不得", md)

    def test_verified_only_precision_identity_and_control_ht(self):
        sheet = _sheet()
        its = _items_by_cid(sheet)
        labels = {
            its["PART#0"]["id"]: _rec(its["PART#0"], "T"),
            its["PART#1"]["id"]: _rec(its["PART#1"], "A"),
            its["PART#2"]["id"]: _rec(its["PART#2"], "?"),
            its["PART#3"]["id"]: _rec(its["PART#3"], "T"),
            its["CTRL#0"]["id"]: _rec(its["CTRL#0"], "T"),
            its["CTRL#1"]["id"]: _rec(its["CTRL#1"], "A"),
            its["CTRL#2"]["id"]: _rec(its["CTRL#2"], "A"),
            # pending / needs_recheck 不计分
            its["BURIED#0-1"]["id"]: _rec(its["BURIED#0-1"], "T",
                                          review_status="pending", reviewer=""),
            its["BURIED#2-3"]["id"]: _rec(its["BURIED#2-3"], "T",
                                          review_status="needs_recheck"),
            # 身份引用不一致：IDENTITY_REJECTED，不进入指标
            its["SI#0-1"]["id"]: _rec(its["SI#0-1"], "T",
                                      candidate_ref="tampered-ref"),
        }
        doc = p2.build_audit(sheet, labels, active_limit=0)
        part = doc["rules"]["PART_WARN"]
        self.assertEqual(part["complete_frame"], True)
        self.assertEqual(part["precision_status"], "ready")
        self.assertAlmostEqual(part["precision"], 2.0 / 3.0, places=3)
        self.assertIsNotNone(part["precision_ci"])
        self.assertEqual(part["?"], 1)
        buried = doc["rules"]["BURIED_SHEET"]
        self.assertEqual(buried["pending"], 1)
        self.assertEqual(buried["needs_recheck"], 1)
        self.assertEqual(buried["T"], 0)
        self.assertIsNone(buried["precision"])
        self.assertEqual(buried["precision_status"], "no_verified_labels")
        si = doc["rules"]["SELF_INTERSECT"]
        self.assertEqual(si["identity_rejected"], 1)
        self.assertEqual(si["verified"], 0)
        control = doc["rules"]["CONTROL"]
        self.assertEqual(control["precision"], None)
        self.assertEqual(control["precision_status"], "not_applicable_control")
        self.assertEqual(control["T"], 1)
        self.assertEqual(control["A"], 2)
        self.assertAlmostEqual(control["estimated_missed_parts"], 2.0)
        self.assertEqual(control["ht_status"], "ready")
        # PART 帧有 ?，不得发布 part 召回
        part_recall = doc["category_recall"]["part"]
        self.assertEqual(part_recall["status"], "withheld")
        self.assertIsNone(part_recall["value"])
        self.assertIn("?", part_recall["reason"])
        md = p2.to_markdown(doc)
        self.assertIn("PART_WARN", md)

    def test_part_recall_ready_only_with_complete_frames(self):
        sheet = _sheet()
        its = _items_by_cid(sheet)
        labels = {}
        for cid, lbl in (("PART#0", "T"), ("PART#1", "T"),
                         ("PART#2", "A"), ("PART#3", "A"),
                         ("CTRL#0", "T"), ("CTRL#1", "A"), ("CTRL#2", "A")):
            labels[its[cid]["id"]] = _rec(its[cid], lbl)
        doc = p2.build_audit(sheet, labels, active_limit=0)
        rr = doc["category_recall"]["part"]
        self.assertEqual(rr["status"], "ready")
        # TP=2 个已报真缺陷；CONTROL 1 个 T / p=0.5 → HT 漏检 2；recall=2/(2+2)=0.5
        self.assertEqual(rr["tp_alert_parts"], 2)
        self.assertAlmostEqual(rr["ht_missed_parts"], 2.0)
        self.assertAlmostEqual(rr["value"], 0.5)
        # 给 CONTROL 加一个已复核 ? 后必须收回召回
        labels[its["CTRL#2"]["id"]] = _rec(its["CTRL#2"], "?")
        doc2 = p2.build_audit(sheet, labels, active_limit=0)
        self.assertEqual(doc2["category_recall"]["part"]["status"], "withheld")
        self.assertIsNone(doc2["category_recall"]["part"]["value"])

    def test_agreement_kappa_disagreements_and_missing_pair(self):
        sheet = _sheet()
        its = _items_by_cid(sheet)
        labels = {
            its["PART#0"]["id"]: _rec(its["PART#0"], "T",
                                      annotator_label="T", reviewer_label="T"),
            its["PART#1"]["id"]: _rec(its["PART#1"], "T",
                                      annotator_label="T", reviewer_label="T"),
            its["PART#2"]["id"]: _rec(its["PART#2"], "A",
                                      annotator_label="A", reviewer_label="A"),
            its["PART#3"]["id"]: _rec(its["PART#3"], "A",
                                      annotator_label="T", reviewer_label="A",
                                      review_status="needs_recheck"),
            # 直接 reviewed 但没有独立首轮标签：不计入一致性
            its["BURIED#0-1"]["id"]: _rec(its["BURIED#0-1"], "T"),
            # 身份不一致：忽略
            its["SI#0-1"]["id"]: _rec(its["SI#0-1"], "T",
                                      candidate_ref="tampered",
                                      annotator_label="T", reviewer_label="A"),
        }
        doc = p2.build_audit(sheet, labels, active_limit=0)
        ag = doc["agreement"]
        ov = ag["overall"]
        self.assertEqual(ov["paired"], 4)
        self.assertEqual(ov["agreements"], 3)
        self.assertAlmostEqual(ov["agreement"], 0.75)
        self.assertAlmostEqual(ov["kappa"], 0.5)
        self.assertEqual(len(ag["disagreements"]), 1)
        self.assertEqual(ag["disagreements"][0]["id"], its["PART#3"]["id"])
        self.assertEqual(ag["by_rule"]["PART_WARN"]["paired"], 4)
        self.assertGreaterEqual(ag["records_missing_independent_pair"], 1)
        attr = doc["error_attribution"]
        self.assertTrue(any(g["stratum"] == "PART_WARN/multi/碎件" for g in attr))

    def test_two_pass_blind_merge_agrees_or_marks_needs_recheck(self):
        sheet = _sheet()
        its = _items_by_cid(sheet)

        def pending(item, label, who):
            return _rec(item, label, annotator=who, reviewer="",
                        review_status="pending", annotator_label=label,
                        reviewer_label="")

        pass_a = {
            its["PART#0"]["id"]: pending(its["PART#0"], "T", "alice"),
            its["PART#1"]["id"]: pending(its["PART#1"], "T", "alice"),
            its["PART#2"]["id"]: pending(its["PART#2"], "A", "alice"),
            its["PART#3"]["id"]: pending(its["PART#3"], "T", "alice"),
            its["BURIED#0-1"]["id"]: pending(its["BURIED#0-1"], "A", "alice"),
            its["SI#0-1"]["id"]: pending(its["SI#0-1"], "T", "alice"),
        }
        pass_b = {
            its["PART#0"]["id"]: pending(its["PART#0"], "T", "bob"),
            its["PART#1"]["id"]: pending(its["PART#1"], "T", "bob"),
            its["PART#2"]["id"]: pending(its["PART#2"], "A", "bob"),
            its["PART#3"]["id"]: pending(its["PART#3"], "A", "bob"),
            its["SI#0-1"]["id"]: pending(its["SI#0-1"], "A", "bob"),
        }
        pass_b[its["SI#0-1"]["id"]]["candidate_ref"] = "tampered"
        doc = p2.build_audit(sheet, pass_a, second_labels=pass_b, active_limit=0)
        mg = doc["label_merge"]
        self.assertTrue(mg["merged"])
        self.assertEqual(mg["paired_candidates"], 5)
        self.assertEqual(mg["agreed_verified"], 3)
        self.assertEqual(mg["disagreed_needs_recheck"], 1)
        self.assertEqual(mg["single_pass_only"], 1)
        self.assertEqual(mg["identity_conflict"], 1)
        part = doc["rules"]["PART_WARN"]
        self.assertEqual(part["verified"], 3)
        self.assertEqual(part["needs_recheck"], 1)
        self.assertEqual(part["T"], 2)
        self.assertEqual(part["A"], 1)
        self.assertFalse(part["complete_frame"])
        self.assertIsNone(part["precision"])
        self.assertAlmostEqual(part["observed_precision"], 2.0 / 3.0, places=3)
        self.assertEqual(doc["rules"]["SELF_INTERSECT"]["identity_rejected"], 1)
        ov = doc["agreement"]["overall"]
        self.assertEqual(ov["paired"], 4)
        self.assertEqual(ov["agreements"], 3)
        self.assertAlmostEqual(ov["kappa"], 0.5)
        self.assertEqual(len(doc["agreement"]["disagreements"]), 1)
        self.assertEqual(doc["agreement"]["disagreements"][0]["id"], its["PART#3"]["id"])
        md = p2.to_markdown(doc)
        self.assertIn("双路独立盲标合并", md)

    def test_third_party_arbitration_resolves_dispute_without_overwriting_labels(self):
        sheet = _sheet()
        its = _items_by_cid(sheet)

        def pending(item, label, who):
            return _rec(item, label, annotator=who, reviewer="",
                        review_status="pending", annotator_label=label)

        pass_a = {
            its["PART#0"]["id"]: pending(its["PART#0"], "T", "alice"),
            its["PART#1"]["id"]: pending(its["PART#1"], "A", "alice"),
            its["PART#2"]["id"]: pending(its["PART#2"], "T", "alice"),
            its["PART#3"]["id"]: pending(its["PART#3"], "T", "alice"),
        }
        pass_b = {
            its["PART#0"]["id"]: pending(its["PART#0"], "T", "bob"),
            its["PART#1"]["id"]: pending(its["PART#1"], "A", "bob"),
            its["PART#2"]["id"]: pending(its["PART#2"], "T", "bob"),
            its["PART#3"]["id"]: pending(its["PART#3"], "A", "bob"),
        }
        arbitration = {
            its["PART#3"]["id"]: {
                "candidate_ref": its["PART#3"]["candidate_ref"],
                "annotator_label": "T",
                "reviewer_label": "A",
                "arbitrator": "carol",
                "final_label": "A",
                "reason": "复核后确认该面片属于合理结构",
                "timestamp": "2026-12-21T10:00:00+08:00",
            }
        }
        doc = p2.build_audit(sheet, pass_a, second_labels=pass_b,
                             arbitration=arbitration, active_limit=0)
        part = doc["rules"]["PART_WARN"]
        self.assertEqual(part["complete_frame"], True)
        self.assertAlmostEqual(part["precision"], 0.5)
        self.assertEqual((part["T"], part["A"], part["needs_recheck"]), (2, 2, 0))
        arb = doc["arbitration"]
        self.assertEqual((arb["submitted"], arb["applied"], arb["rejected"]), (1, 1, 0))
        self.assertEqual(arb["adopted_reviewer"], 1)
        self.assertEqual(arb["adopted_annotator"], 0)
        self.assertEqual(arb["third_label"], 0)
        self.assertEqual((arb["changed_vs_annotator"], arb["changed_vs_reviewer"]), (1, 0))
        self.assertEqual(arb["disagreements_total"], 1)
        self.assertEqual(arb["arbitration_rate"], 1.0)
        applied = arb["applied_records"][0]
        self.assertEqual((applied["annotator_label"], applied["reviewer_label"],
                          applied["arbitrator"], applied["final_label"]),
                         ("T", "A", "carol", "A"))
        dis = doc["agreement"]["disagreements"][0]
        self.assertEqual((dis["annotator_label"], dis["reviewer_label"],
                          dis["final_label"], dis["arbitrated"]),
                         ("T", "A", "A", True))
        md = p2.to_markdown(doc)
        self.assertIn("第三人仲裁记录", md)
        self.assertIn("carol", md)

    def test_arbitration_rejects_non_independent_or_inconsistent_records(self):
        sheet = _sheet()
        its = _items_by_cid(sheet)

        def pending(item, label, who):
            return _rec(item, label, annotator=who, reviewer="",
                        review_status="pending", annotator_label=label)

        its["BURIED#0-1"]["target_shell_audit"] = {
            "exec": "UNVERIFIED", "reason": "target_audit_budget"}
        pass_a = {
            its["PART#1"]["id"]: pending(its["PART#1"], "T", "alice"),
            its["PART#2"]["id"]: pending(its["PART#2"], "T", "alice"),
            its["PART#3"]["id"]: pending(its["PART#3"], "T", "alice"),
            its["BURIED#0-1"]["id"]: pending(its["BURIED#0-1"], "T", "alice"),
        }
        pass_b = {
            its["PART#1"]["id"]: pending(its["PART#1"], "A", "bob"),
            its["PART#2"]["id"]: pending(its["PART#2"], "T", "bob"),
            its["PART#3"]["id"]: pending(its["PART#3"], "A", "bob"),
            its["BURIED#0-1"]["id"]: pending(its["BURIED#0-1"], "A", "bob"),
        }
        base3 = {
            "candidate_ref": its["PART#3"]["candidate_ref"],
            "annotator_label": "T",
            "reviewer_label": "A",
            "arbitrator": "carol",
            "final_label": "A",
            "reason": "确认",
            "timestamp": "2026-12-21T10:00:00+08:00",
        }
        bad = [
            dict(base3, arbitrator="bob"),  # 仲裁人 = 复核人
            dict(base3, reviewer_label="?"),  # 与原始两路标签不一致
            dict(base3, candidate_id=its["PART#3"]["id"],
                 candidate_ref="tampered-ref"),
            dict(base3, reason=""),
            dict(base3, candidate_id=its["PART#2"]["id"],
                 candidate_ref=its["PART#2"]["candidate_ref"]),  # 一致样本不应仲裁
            dict(base3, candidate_id=its["BURIED#0-1"]["id"],
                 candidate_ref=its["BURIED#0-1"]["candidate_ref"]),  # 参考壳未核验
        ]
        doc = p2.build_audit(sheet, pass_a, second_labels=pass_b,
                             arbitration=bad, active_limit=0)
        arb = doc["arbitration"]
        self.assertEqual((arb["submitted"], arb["applied"], arb["rejected"]), (6, 0, 6))
        self.assertEqual(
            [e["reason"] for e in arb["errors"]],
            ["arbitrator_must_be_third_party", "labels_mismatch_with_source",
             "candidate_ref_mismatch", "missing_reason_or_timestamp",
             "not_needs_recheck", "target_shell_unverified"])
        self.assertEqual(doc["rules"]["BURIED_SHEET"]["verified"], 0)
        self.assertEqual(doc["rules"]["BURIED_SHEET"]["needs_recheck"], 1)
        part = doc["rules"]["PART_WARN"]
        self.assertEqual(part["needs_recheck"], 2)
        self.assertEqual(part["verified"], 1)
        self.assertFalse(part["complete_frame"])
        self.assertIsNone(part["precision"])

    def test_active_queue_coverage_gap_and_adjudication_queue(self):
        sheet = _sheet()
        its = _items_by_cid(sheet)
        labels = {
            its["PART#0"]["id"]: _rec(its["PART#0"], "T"),
            its["WELD#0-1"]["id"]: _rec(its["WELD#0-1"], "A",
                                        annotator_label="T", reviewer_label="A",
                                        review_status="needs_recheck"),
        }
        doc = p2.build_audit(sheet, labels, active_limit=20, seed="fixed")
        act = doc["active_sampling"]
        self.assertEqual([a["id"] for a in act["adjudication_queue"]],
                         [its["WELD#0-1"]["id"]])
        selected_ids = [c["id"] for c in act["selected"]]
        self.assertNotIn(its["WELD#0-1"]["id"], selected_ids)
        self.assertNotIn(its["PART#0"]["id"], selected_ids)  # 已验证的不再抽查
        # 同属 multi/碎件 分层的其余未标候选应体现已核验 1 与覆盖折减
        # 构造一个同分层未标候选来确认 coverage_gap=0.5
        sheet2 = copy.deepcopy(sheet)
        extra = _item("PART_WARN", "PART#9", part=9, topo="multi", severity="WARN",
                      reason="碎件（multi 且洞占比>50%）", hole_ratio=0.50, faces=70)
        sheet2["assets"][0]["items"].append(extra)
        its2 = _items_by_cid(sheet2)
        labels2 = {its2["PART#0"]["id"]: _rec(its2["PART#0"], "T")}
        doc2 = p2.build_audit(sheet2, labels2, active_limit=20, seed="fixed")
        picked = {c["id"]: c for c in doc2["active_sampling"]["selected"]}
        self.assertIn(extra["id"], picked)
        self.assertEqual(picked[extra["id"]]["stratum_verified"], 1)
        self.assertEqual(picked[extra["id"]]["coverage_gap"], 0.5)


if __name__ == "__main__":
    unittest.main()