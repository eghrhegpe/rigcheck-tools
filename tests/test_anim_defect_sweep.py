# -*- coding: utf-8 -*-
"""缺陷注入协议/灵敏度扫描测试：纯逻辑 + Blender 真实小幅扫描。

用法：python3 tests/test_anim_defect_sweep.py
无 Blender 时自动跳过 Blender 集成用例（纯协议分析仍运行）。
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.registry import blender_path  # noqa: E402
from anim.anim_defect_protocol import (  # noqa: E402
    DefectCase, analyze_detection_curve, evaluate_detection, evaluate_playback_report,
    run_protocol_matrix, single_frame_spike_case, single_frame_spike_truth, summarize_sweep,
)

BLENDER = blender_path.find()


def _probe_doc(frame=3, mm=20.0, over=3):
    frames = [{"action": "spike", "frame": f, "max_mm": mm if f == frame else 0.0,
               "over": over if f == frame else 0} for f in range(1, 6)]
    return {"gate_mm": 0.9, "frames": frames,
            "edge_summary": [{"action": "spike", "worst_edge_mm": mm,
                              "edges_over_gate": over, "edges_total": 3}]}


def _defect_doc(frame=3, mm=20.0, over_frames=1):
    return {"gate_mm": 0.9,
            "action_summary": {"spike": {"worst_mm": mm, "worst_frame": frame,
                                         "over_frames": over_frames}},
            "poses": [{"action": "spike", "frame": frame, "max_mm": mm, "over": 3}]}


class TestDefectProtocolPure(unittest.TestCase):
    def test_protocol_case_declares_truth_and_invariants(self):
        case = single_frame_spike_case(10.0)
        self.assertIsInstance(case, DefectCase)
        self.assertEqual(case.injector, "single_frame_edge_spike")
        self.assertEqual(case.parameters["amplitude_mm"], 10.0)
        self.assertEqual(case.expected_detectors, ["anim_probe", "anim_defect_export"])
        self.assertEqual(case.expected_codes, ["EDGE_OVER_GATE"])
        self.assertEqual(case.affected_frames, [3])

    def test_evaluate_detection_matches_oracle_and_localization(self):
        truth = single_frame_spike_truth(100.0, 20.0, 3, 5)
        det = evaluate_detection(truth, _probe_doc(), _defect_doc())
        for name in ("anim_probe", "anim_defect_export"):
            rd = det["detectors"][name]
            self.assertTrue(rd["detected"])
            self.assertTrue(rd["correct"])
            self.assertTrue(rd["localization_ok"])
            self.assertAlmostEqual(rd["magnitude_error_mm"], 0.0)

    def test_wrong_frame_is_detected_but_localization_fails(self):
        truth = single_frame_spike_truth(100.0, 20.0, 3, 5)
        det = evaluate_detection(truth, _probe_doc(frame=2), _defect_doc(frame=2))
        for name in ("anim_probe", "anim_defect_export"):
            rd = det["detectors"][name]
            self.assertTrue(rd["detected"])
            self.assertFalse(rd["localization_ok"])
            self.assertFalse(rd["correct"])

    def test_clean_fixture_false_positive_and_missing_evidence(self):
        truth = single_frame_spike_truth(100.0, 0.0, 3, 5)
        clean_det = evaluate_detection(truth, _probe_doc(frame=3, mm=0.0, over=0),
                                       _defect_doc(frame=1, mm=0.0, over_frames=0))
        for rd in clean_det["detectors"].values():
            self.assertFalse(rd["detected"])
            self.assertTrue(rd["correct"])
            self.assertFalse(rd["false_positive"])
        # 缺报告/缺动作不得判成“未发现 = 正确”
        missing = evaluate_detection(truth, {"frames": [], "edge_summary": []}, None)
        self.assertEqual(missing["detectors"]["anim_probe"]["status"], "UNTESTED")
        self.assertEqual(missing["detectors"]["anim_defect_export"]["status"], "ERROR")

    def test_curve_reports_non_monotonic_without_assuming(self):
        rows = []
        for amp, det in [(0, False), (1, True), (2, False), (5, True)]:
            rows.append({"amplitude_mm": amp, "detection": {"detectors": {
                "anim_probe": {"status": "OK", "detected": det, "correct": det,
                               "localization_ok": det if det else None,
                               "magnitude_error_mm": 0.0 if det else None}}}})
        s = analyze_detection_curve(rows, "anim_probe")
        self.assertFalse(s["monotonic"])
        self.assertEqual(s["min_detected_mm"], 1)
        self.assertFalse(s["false_positive_clean"])
        self.assertEqual(s["recall"], 0.6667)
        full = summarize_sweep(rows, ["anim_probe"])
        self.assertIn("anim_probe", full)


    def test_protocol_matrix_detects_injected_criteria_and_playback_defects(self):
        m = run_protocol_matrix()
        self.assertEqual(m["criteria"][0]["observed_code"], "OK")
        self.assertTrue(all(r["detected"] for r in m["criteria"]))
        self.assertTrue(all(r.get("unrelated_rules_stable") for r in m["criteria"][1:]))
        self.assertTrue(all(r["detected"] for r in m["playback_pure"]))
        codes = {r["id"]: r["observed_code"] for r in m["criteria"]}
        self.assertEqual(codes["anim.clip.knee_behind"], "KNEE_BEHIND")
        self.assertEqual(codes["anim.clip.foot_slip"], "FOOT_SLIP")
        self.assertEqual(codes["anim.clip.float"], "FLOAT")

    def test_playback_report_missing_case_is_untested_not_pass(self):
        rows = evaluate_playback_report({"clips": [{"name": "clean_play", "verdict": "PLAYS",
                                                      "leg_mm": 10, "arm_mm": 10, "foot_swing_mm": 10}]})
        by = {r["id"]: r for r in rows}
        self.assertTrue(by["anim.playback_fixture.clean_play"]["detected"])
        self.assertEqual(by["anim.playback_fixture.dead"]["status"], "UNTESTED")
        self.assertIsNone(by["anim.playback_fixture.dead"]["detected"])


@unittest.skipUnless(os.path.exists(BLENDER), "本机没有 blender")
class TestDefectSweepBlender(unittest.TestCase):
    def test_single_frame_spike_sensitivity_scan_real_blender(self):
        from tools.gate.anim_defect_sweep import sweep_spike
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "sweep.json"
            report = sweep_spike(BLENDER, out, [0.0, 1.0, 20.0], timeout=180)
            self.assertTrue(out.exists())
            self.assertEqual(report["status"], "OK")
            self.assertEqual(len(report["rows"]), 3)
            for name in ("anim_probe", "anim_defect_export"):
                s = report["summary"][name]
                self.assertFalse(s["false_positive_clean"])
                self.assertEqual(s["min_detected_mm"], 1.0)
                self.assertEqual(s["detection_sequence"][0]["amplitude_mm"], 1.0)
                self.assertEqual(s["localization_accuracy"], 1.0)
                self.assertEqual(s["max_magnitude_error_mm"], 0.0)
                self.assertTrue(s["monotonic"])
            row20 = [r for r in report["rows"] if r["amplitude_mm"] == 20.0][0]
            for name in ("anim_probe", "anim_defect_export"):
                rd = row20["detection"]["detectors"][name]
                self.assertEqual(rd["worst_frame"], 3)
                self.assertAlmostEqual(rd["worst_mm"], 20.0, places=2)


    def test_playback_fixture_real_blender_matrix(self):
        from tools.gate.anim_defect_sweep import run_protocol_defect_matrix
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "matrix.json"
            rep = run_protocol_defect_matrix(BLENDER, out, timeout=180)
            self.assertEqual(rep["status"], "OK")
            self.assertEqual(rep["summary"]["detected"], rep["summary"]["tested"])
            by = {r["id"]: r for r in rep["playback_blender"]}
            self.assertEqual(by["anim.playback_fixture.no_bind"]["observed_code"], "NO_BIND")
            self.assertEqual(by["anim.playback_fixture.arms_only"]["observed_code"], "ARMS_ONLY")
            self.assertEqual(by["anim.playback_fixture.no_lift"]["observed_code"], "NO_LIFT")
            self.assertEqual(by["anim.playback_fixture.dead"]["observed_code"], "DEAD")
            self.assertTrue(by["anim.playback_fixture.clean_play"]["unrelated_metrics_stable"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
