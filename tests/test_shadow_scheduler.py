# -*- coding: utf-8 -*-
"""资源画像 + 影子调度回归测试（不改变正式 CI 覆盖范围）。"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.ci import repo_facts as RF  # noqa: E402
from infrastructure.ci import shadow_scheduler as SS  # noqa: E402


def _write(root: Path, rel: str, text: str) -> None:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _build_repo(root: Path) -> None:
    _write(root, "core/a.py", "def a():\n    return 1\n")
    _write(root, "core/b.py", "from core.a import a\n\ndef b():\n    return a()\n")
    _write(root, "tests/test_a.py", "from core.a import a\nassert a() == 1\n")
    _write(root, "tests/test_b.py", "from core.b import b\nassert b() == 1\n")
    _write(root, "tests/test_slow.py", "from core.a import a\nassert a() == 1\n")
    _write(root, "baselines/ci_regression_weights.json", json.dumps({
        "default_seconds": 0.14,
        "seconds": {"tests/test_a.py": 0.2, "tests/test_b.py": 5.0, "tests/test_slow.py": 4.0},
    }))


class ShadowSchedulerTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _build_repo(self.root)
        self.snap = RF.build_snapshot(self.root, use_cache=False)

    def tearDown(self):
        self._tmp.cleanup()

    def test_resource_profiles_merge_history_without_faking_missing_values(self):
        hist = {"tests": {"tests/test_a.py": {
            "duration_p50": 0.18, "duration_p95": 0.4,
            "failure_rate": 0.25, "last_success": "2026-12-20", "timeout_seconds": 30,
        }}}
        profiles = SS.build_resource_profiles(self.snap, hist)
        pa = profiles["tests/test_a.py"]
        self.assertEqual(pa["duration_p50"], 0.18)
        self.assertEqual(pa["duration_p95"], 0.4)
        self.assertEqual(pa["duration_estimate_s"], 0.2)
        self.assertEqual(pa["duration_source"], "history")
        self.assertEqual(pa["failure_rate"], 0.25)
        self.assertEqual(pa["timeout_seconds"], 30)
        self.assertTrue(pa["history_backed"])
        pb = profiles["tests/test_b.py"]
        self.assertIsNone(pb["duration_p50"])
        self.assertIsNone(pb["duration_p95"])
        self.assertEqual(pb["duration_estimate_s"], 5.0)
        self.assertEqual(pb["duration_source"], "weight_estimate")
        self.assertIsNone(pb["failure_rate"])
        self.assertIsNone(pb["timeout_seconds"])
        self.assertFalse(pb["history_backed"])
        self.assertEqual(pb["resource_class"], "heavy")

    def test_resource_profiles_mark_history_confidence_and_drift(self):
        hist = {"tests": {
            "tests/test_a.py": {
                "duration_p50": 1.0, "duration_p95": 1.2, "failure_rate": 0.0,
                "sample_count": 8, "duration_drift_ratio": 1.05,
                "duration_trend": "stable",
            },
            "tests/test_b.py": {
                "duration_p50": 5.0, "duration_p95": 5.2, "failure_rate": 0.0,
                "sample_count": 8, "duration_drift_ratio": 1.8,
                "duration_trend": "growing",
            },
            "tests/test_slow.py": {
                "duration_p50": 4.0, "duration_p95": 4.2, "failure_rate": 0.0,
                "sample_count": 2, "duration_drift_ratio": 1.0,
                "duration_trend": "stable",
            },
        }}
        profiles = SS.build_resource_profiles(self.snap, hist)
        a = profiles["tests/test_a.py"]
        b = profiles["tests/test_b.py"]
        c = profiles["tests/test_slow.py"]
        self.assertEqual(a["history_confidence"], "high")
        self.assertEqual(a["history_sample_count"], 8)
        self.assertEqual(a["duration_drift_ratio"], 1.05)
        self.assertEqual(b["history_confidence"], "low")
        self.assertEqual(b["duration_trend"], "growing")
        self.assertEqual(c["history_confidence"], "low")
        self.assertEqual(SS._confidence_counts(profiles),
                         {"high": 1, "medium": 0, "low": 2, "none": 0})

    def test_history_backed_requires_real_numeric_history_and_splits_lanes(self):
        hist = {"tests": {"tests/test_a.py": {
            "sample_count": 0, "skipped_count": 2, "notest_count": 1,
            "duration_p50": None, "duration_p95": None, "failure_rate": None,
        }}}
        profiles = SS.build_resource_profiles(self.snap, hist)
        pa = profiles["tests/test_a.py"]
        self.assertFalse(pa["history_backed"])
        self.assertEqual(pa["history_confidence"], "none")
        lane = SS._profile_lane_summary({
            "a": {"requires_blender": False, "history_backed": True,
                  "duration_source": "history"},
            "b": {"requires_blender": True, "history_backed": False,
                  "duration_source": "weight_estimate"},
        })
        self.assertEqual(lane["python"],
                         {"total": 1, "history_backed": 1, "history_duration": 1})
        self.assertEqual(lane["blender"],
                         {"total": 1, "history_backed": 0, "history_duration": 0})

    def test_shadow_layers_and_no_official_coverage_change(self):
        schedule = SS.build_shadow_schedule(self.snap, ["core/a.py"])
        self.assertTrue(schedule["shadow_only"])
        self.assertTrue(schedule["official_coverage_unchanged"])
        layers = schedule["layers"]
        self.assertEqual(layers["L0"]["tests"], ["tests/test_a.py"])
        self.assertEqual(layers["L1"]["tests"], ["tests/test_a.py", "tests/test_slow.py"])
        self.assertEqual(layers["L2"]["tests"],
                         ["tests/test_a.py", "tests/test_b.py", "tests/test_slow.py"])
        self.assertEqual(layers["L3"]["count"], 3)
        self.assertEqual(layers["L4"]["tests"], sorted(self.snap["tests"]))
        self.assertGreater(layers["L2"]["predicted_cost_s"], layers["L0"]["predicted_cost_s"])
        self.assertEqual(schedule["risk"]["changed_files"], 1)

    def test_infrastructure_change_is_conservative_full_fallback(self):
        write = self.root / "infrastructure" / "x.py"
        write.parent.mkdir(parents=True, exist_ok=True)
        write.write_text("x = 1\n", encoding="utf-8")
        schedule = SS.build_shadow_schedule(self.snap, ["infrastructure/x.py"])
        self.assertTrue(schedule["risk"]["full_fallback"])
        self.assertEqual(schedule["layers"]["L1"]["tests"], sorted(self.snap["tests"]))
        self.assertEqual(schedule["layers"]["L2"]["tests"], sorted(self.snap["tests"]))
        self.assertTrue(schedule["reasons"])

    def test_compare_shadow_and_actual_reports_recall_and_failure_misses(self):
        schedule = SS.build_shadow_schedule(self.snap, ["core/a.py"])
        actual = {
            "executed": ["tests/test_a.py", "tests/test_slow.py"],
            "failed": ["tests/test_slow.py"],
            "duration_s": 6.2,
        }
        baseline = {"verified": True,
                    "required_tests": ["tests/test_a.py", "tests/test_slow.py"]}
        cmp = SS.compare_shadow_and_actual(schedule, actual, root=self.root,
                                           complete_baseline=baseline)
        self.assertTrue(cmp["official_coverage_unchanged"])
        self.assertEqual(cmp["coverage_confidence"], "VERIFIED")
        self.assertEqual(cmp["coverage_recall"]["L2"], 1.0)
        self.assertEqual(cmp["coverage_recall"]["L0"], 0.5)
        self.assertEqual(cmp["layers"]["L0"]["failure_misses"], ["tests/test_slow.py"])
        self.assertEqual(cmp["layers"]["L0"]["failure_miss_rate"], 1.0)
        self.assertEqual(cmp["layers"]["L2"]["failure_misses"], [])
        self.assertEqual(cmp["layers"]["L2"]["failure_miss_rate"], 0.0)
        self.assertEqual(cmp["layers"]["L2"]["missing_required"], [])
        self.assertEqual(cmp["actual"]["failed_count"], 1)
        self.assertTrue(cmp["actual"]["failure_miss_evaluable"])
        self.assertEqual(cmp["layers"]["L0"]["executed_recall"], 0.5)
        self.assertEqual(cmp["layers"]["L0"]["missing_executed"], ["tests/test_slow.py"])
        self.assertEqual(cmp["layers"]["L2"]["executed_recall"], 1.0)
        self.assertEqual(cmp["layers"]["L2"]["missing_executed"], [])
        cost = cmp["cost_summary"]
        self.assertEqual(cost["actual_executed_test_s"], 6.2)
        self.assertEqual(cost["predicted_full_test_s"],
                         cmp["layers"]["L4"]["predicted_cost_s"])
        self.assertEqual(cost["actual_over_predicted_ratio"], round(6.2 / 9.2, 4))
        self.assertEqual(cost["layers"]["L2"]["predicted_saving_vs_actual_s"], -3.0)
        self.assertEqual(cost["layers"]["L0"]["predicted_saving_vs_actual_s"], 6.0)

    def test_without_verified_baseline_recall_is_unknown_not_executed_copy(self):
        schedule = SS.build_shadow_schedule(self.snap, ["core/a.py"])
        actual = {"executed": ["tests/test_a.py"], "failed": []}
        cmp = SS.compare_shadow_and_actual(schedule, actual, root=self.root)
        self.assertEqual(cmp["coverage_confidence"], "UNKNOWN")
        self.assertIsNone(cmp["coverage_recall"]["L2"])
        self.assertIsNone(cmp["layers"]["L2"]["missing_required"])
        self.assertIsNone(cmp["layers"]["L2"]["coverage_recall"])
        self.assertIsNone(cmp["actual"]["required_count"])
        unverified = {"executed": ["tests/test_a.py"],
                      "required_tests": ["tests/test_a.py"], "verified": False}
        cmp2 = SS.compare_shadow_and_actual(schedule, unverified, root=self.root)
        self.assertEqual(cmp2["coverage_confidence"], "UNKNOWN")
        self.assertIsNone(cmp2["coverage_recall"]["L0"])

    def test_compare_accepts_testrun_report_and_classifies_statuses(self):
        schedule = SS.build_shadow_schedule(self.snap, ["core/a.py"])
        cmp = SS.compare_shadow_and_actual(schedule, {"report": [
            {"file": "test_a.py", "status": "PASS"},
            {"file": "test_b.py", "status": "FAIL"},
            {"file": "test_slow.py", "status": "SKIP"},
            {"file": "test_slow.py", "status": "ENV"},
            {"file": "test_b.py", "status": "TIMEOUT"},
        ]}, root=self.root)
        self.assertEqual(cmp["actual"]["selected_count"], 3)
        self.assertEqual(cmp["actual"]["executed_count"], 2)
        self.assertEqual(cmp["actual"]["skipped_count"], 1)
        self.assertEqual(cmp["actual"]["unknown_count"], 1)
        self.assertEqual(cmp["actual"]["failed_count"], 1)
        self.assertEqual(cmp["coverage_confidence"], "UNKNOWN")
        self.assertIsNone(cmp["coverage_recall"]["L1"])
        self.assertEqual(cmp["layers"]["L1"]["failure_misses"], ["tests/test_b.py"])
        self.assertEqual(cmp["layers"]["L1"]["extra_vs_executed"],
                         ["tests/test_slow.py"])

    def test_compare_classifies_pass_retry_inline_and_known_as_executed(self):
        schedule = SS.build_shadow_schedule(self.snap, ["core/a.py"])
        cmp = SS.compare_shadow_and_actual(schedule, {"report": [
            {"file": "test_a.py", "status": "PASS_RETRY"},
            {"file": "test_b.py", "status": "PASS_INLINE"},
            {"file": "test_slow.py", "status": "KNOWN"},
        ]}, root=self.root)
        self.assertEqual(cmp["actual"]["executed_count"], 3)
        self.assertEqual(cmp["actual"]["failed_count"], 1)
        self.assertTrue(cmp["actual"]["failure_miss_evaluable"])
        self.assertEqual(cmp["actual"]["unknown_count"], 0)
        self.assertEqual(cmp["actual"]["skipped_count"], 0)
        self.assertEqual(cmp["profile_summary"], {
            "total": 3, "history_backed": 0, "history_duration": 0,
            "history_confidence": {"high": 0, "medium": 0, "low": 0, "none": 3},
            "by_lane": {
                "python": {"total": 3, "history_backed": 0, "history_duration": 0},
                "blender": {"total": 0, "history_backed": 0, "history_duration": 0},
            },
        })

    def test_combine_actual_records_filters_baseline_run_and_dedupes(self):
        records = [
            {"meta": {"run_id": 1001, "attempt": 1, "shard": "1"},
             "payload": {"report": [
                 {"path": "tests/test_a.py", "status": "PASS_RETRY", "_secs": 1.5},
                 {"path": "tests/test_a.py", "status": "PASS_RETRY", "_secs": 1.5},
                 {"path": "tests/test_b.py", "status": "SKIP", "_secs": 99.0},
                 {"path": "tests/test_slow.py", "status": "TIMEOUT", "_secs": 88.0},
             ]}},
            {"meta": {"run_id": 1001, "attempt": 1, "shard": "2"},
             "payload": {"report": [
                 {"path": "tests/test_slow.py", "status": "PASS_INLINE", "_secs": 2.25},
                 {"path": "tests/test_b.py", "status": "KNOWN", "_secs": 3.0},
             ]}},
            {"meta": {"run_id": 1002, "attempt": 1, "shard": "1"},
             "payload": {"report": [
                 {"path": "tests/test_a.py", "status": "PASS", "_secs": 50.0},
             ]}},
        ]
        actual = SS.combine_actual_records(records, run_id=1001, attempt=1)
        self.assertEqual(actual["selected"],
                         ["tests/test_a.py", "tests/test_b.py", "tests/test_slow.py"])
        self.assertEqual(actual["executed"], actual["selected"])
        self.assertEqual(actual["failed"], ["tests/test_b.py"])
        self.assertEqual(actual["skipped"], [])
        self.assertEqual(actual["unknown"], [])  # test_slow TIMEOUT 被后续分片执行覆盖为集合语义
        self.assertEqual(actual["duration_s"], 6.75)

    def test_combine_actual_records_preserves_unknown_only_when_never_executed(self):
        records = [
            {"meta": {"run_id": 2001, "attempt": 1, "shard": "1"},
             "payload": {"report": [
                 {"path": "tests/test_a.py", "status": "PASS", "_secs": 1.0},
                 {"path": "tests/test_slow.py", "status": "TIMEOUT", "_secs": 50.0},
             ]}},
        ]
        actual = SS.combine_actual_records(records, run_id=2001, attempt=1)
        self.assertEqual(actual["executed"], ["tests/test_a.py"])
        self.assertEqual(actual["unknown"], ["tests/test_slow.py"])
        self.assertEqual(actual["duration_s"], 1.0)

    def test_cli_evaluates_combined_real_artifact_reports_with_history_and_baseline(self):
        art = self.root / "run-500" / "attempt-1" / "regression-1-1" / "regression.json"
        art.parent.mkdir(parents=True, exist_ok=True)
        art.write_text(json.dumps({"report": [
            {"path": "tests/test_a.py", "file": "test_a.py", "status": "PASS", "_secs": 0.2},
            {"path": "tests/test_b.py", "file": "test_b.py", "status": "PASS_RETRY", "_secs": 5.0},
            {"path": "tests/test_slow.py", "file": "test_slow.py", "status": "PASS_INLINE", "_secs": 4.0},
        ]}), encoding="utf-8")
        hist_path = self.root / "history.json"
        hist_path.write_text(json.dumps({"schema": "ci-test-history/v1", "tests": {
            "tests/test_a.py": {"duration_p50": 0.19, "duration_p95": 0.3,
                                "failure_rate": 0.0, "last_success": "2026-12-21T06:00:00Z"},
            "tests/test_b.py": {"duration_p50": 4.9, "duration_p95": 6.0,
                                "failure_rate": 0.1, "last_success": "2026-12-21T06:00:00Z"},
            "tests/test_slow.py": {"duration_p50": 3.8, "duration_p95": 4.5,
                                   "failure_rate": 0.0, "last_success": "2026-12-21T06:00:00Z"},
        }}), encoding="utf-8")
        baseline_path = self.root / "baseline.json"
        baseline_path.write_text(json.dumps({
            "schema": "ci-test-baseline/v1", "verified": True, "run_id": 500, "attempt": 1,
            "required_tests": ["tests/test_a.py", "tests/test_b.py", "tests/test_slow.py"],
        }), encoding="utf-8")
        out = self.root / "shadow_eval.json"
        summary_md = self.root / "shadow_summary.md"
        with mock.patch("builtins.print") as pr:
            rc = SS.main([
                "--root", str(self.root), "--changed", "core/a.py",
                "--history", str(hist_path), "--baseline", str(baseline_path),
                "--artifacts", str(self.root / "run-500"),
                "--out", str(out), "--summary-md", str(summary_md),
            ])
        self.assertEqual(rc, 0)
        doc = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "shadow-comparison/v1")
        self.assertEqual(doc["coverage_confidence"], "VERIFIED")
        self.assertEqual(doc["coverage_recall"]["L4"], 1.0)
        self.assertEqual(doc["actual"]["executed_count"], 3)
        self.assertEqual(doc["profile_summary"]["total"], 3)
        self.assertEqual(doc["profile_summary"]["history_backed"], 3)
        self.assertEqual(doc["profile_summary"]["history_duration"], 3)
        self.assertEqual(doc["actual"]["duration_s"], 9.2)
        self.assertFalse(doc["actual"]["failure_miss_evaluable"])
        self.assertEqual(doc["layers"]["L0"]["executed_recall"], round(1 / 3, 4))
        self.assertEqual(doc["cost_summary"]["actual_executed_test_s"], 9.2)
        self.assertEqual(doc["cost_summary"]["actual_over_predicted_ratio"],
                         round(9.2 / doc["cost_summary"]["predicted_full_test_s"], 4))
        md = summary_md.read_text(encoding="utf-8")
        self.assertIn("## Shadow Evaluation", md)
        self.assertIn("confidence: **VERIFIED**", md)
        self.assertIn("actual: executed=3 / required=3", md)
        self.assertIn("| L4 | 3 |", md)
        self.assertIn("正式 CI 仍全量执行", md)
        self.assertIn("失败漏检暂不可评估", md)
        self.assertIn("confidence=VERIFIED", pr.call_args.args[0])

    def test_cli_compares_failed_actual_run_against_baseline_required_tests(self):
        def write_run(run_id, rows):
            art = (self.root / f"run-{run_id}" / "attempt-1" /
                   "regression-1-1" / "regression.json")
            art.parent.mkdir(parents=True, exist_ok=True)
            art.write_text(json.dumps({"report": rows}), encoding="utf-8")
            art2 = (self.root / f"run-{run_id}" / "attempt-1" /
                    "regression-1-2" / "regression.json")
            art2.parent.mkdir(parents=True, exist_ok=True)
            art2.write_text(json.dumps({"report": []}), encoding="utf-8")

        write_run(600, [
            {"path": "tests/test_a.py", "status": "PASS", "_secs": 0.2},
            {"path": "tests/test_b.py", "status": "PASS", "_secs": 5.0},
            {"path": "tests/test_slow.py", "status": "PASS", "_secs": 4.0},
        ])
        write_run(601, [
            {"path": "tests/test_a.py", "status": "PASS", "_secs": 0.2},
            {"path": "tests/test_b.py", "status": "FAIL", "_secs": 5.1},
            {"path": "tests/test_slow.py", "status": "PASS", "_secs": 4.1},
        ])
        baseline_path = self.root / "baseline.json"
        baseline_path.write_text(json.dumps({
            "schema": "ci-test-baseline/v1", "verified": True,
            "run_id": 600, "attempt": 1,
            "required_tests": ["tests/test_a.py", "tests/test_b.py", "tests/test_slow.py"],
        }), encoding="utf-8")
        out = self.root / "failed_shadow_eval.json"
        summary_md = self.root / "failed_shadow_summary.md"
        with mock.patch("builtins.print"):
            rc = SS.main([
                "--root", str(self.root), "--changed", "core/a.py",
                "--baseline", str(baseline_path),
                "--artifacts", str(self.root),
                "--actual-run-id", "601",
                "--out", str(out), "--summary-md", str(summary_md),
            ])
        self.assertEqual(rc, 0)
        doc = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(doc["coverage_confidence"], "VERIFIED")
        self.assertEqual(doc["actual"]["run_id"], 601)
        self.assertEqual(doc["actual"]["baseline_run_id"], 600)
        self.assertFalse(doc["actual"]["matches_baseline_run"])
        self.assertEqual(doc["actual"]["failed_count"], 1)
        self.assertTrue(doc["actual"]["failure_miss_evaluable"])
        self.assertEqual(doc["layers"]["L0"]["failure_misses"], ["tests/test_b.py"])
        self.assertEqual(doc["layers"]["L0"]["failure_miss_rate"], 1.0)
        self.assertEqual(doc["layers"]["L2"]["failure_misses"], [])
        self.assertEqual(doc["layers"]["L2"]["failure_miss_rate"], 0.0)
        self.assertIn("actual run=601/1 baseline run=600/1 same_run=False",
                      summary_md.read_text(encoding="utf-8"))

    def test_cli_actual_run_can_be_diagnosed_without_verified_baseline(self):
        art = self.root / "run-701" / "attempt-1" / "regression-1-1" / "regression.json"
        art.parent.mkdir(parents=True, exist_ok=True)
        art.write_text(json.dumps({"report": [
            {"path": "tests/test_a.py", "status": "PASS", "_secs": 0.2},
            {"path": "tests/test_b.py", "status": "FAIL", "_secs": 5.0},
            {"path": "tests/test_slow.py", "status": "TIMEOUT", "_secs": 7.0},
        ]}), encoding="utf-8")
        out = self.root / "diagnostic_eval.json"
        summary_md = self.root / "diagnostic_summary.md"
        with mock.patch("builtins.print"):
            rc = SS.main([
                "--root", str(self.root), "--changed", "core/a.py",
                "--artifacts", str(self.root), "--actual-run-id", "701",
                "--out", str(out), "--summary-md", str(summary_md),
            ])
        self.assertEqual(rc, 0)
        doc = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(doc["coverage_confidence"], "UNKNOWN")
        self.assertIsNone(doc["coverage_recall"]["L2"])
        self.assertEqual(doc["actual"]["run_id"], 701)
        self.assertIsNone(doc["actual"]["baseline_run_id"])
        self.assertIsNone(doc["actual"]["required_count"])
        self.assertEqual(doc["actual"]["failed_count"], 1)
        self.assertEqual(doc["actual"]["unknown_count"], 1)
        self.assertTrue(doc["actual"]["failure_miss_evaluable"])
        self.assertEqual(doc["layers"]["L0"]["failure_misses"], ["tests/test_b.py"])
        self.assertEqual(doc["layers"]["L0"]["executed_recall"], 0.5)
        self.assertIn("confidence: **UNKNOWN**", summary_md.read_text(encoding="utf-8"))

    def test_cli_writes_shadow_report(self):
        snap_path = RF.save_snapshot(self.snap, self.root / ".gate_cache" / "rf.json")
        out = self.root / "shadow.json"
        with mock.patch("builtins.print"):
            rc = SS.main(["--root", str(self.root), "--snapshot", str(snap_path),
                          "--changed", "core/a.py", "--out", str(out)])
        self.assertEqual(rc, 0)
        doc = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "shadow-schedule/v1")
        self.assertTrue(doc["official_coverage_unchanged"])


class FailureMissAttributionTest(unittest.TestCase):
    """失败漏检归因：哪些层最先捕获失败，低层为什么漏，L0 阈值提高的代价。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        _write(self.root, "core/a.py", "def a():\n    return 1\n")
        _write(self.root, "core/b.py", "from core.a import a\n\ndef b():\n    return a()\n")
        _write(self.root, "tests/test_a.py", "from core.a import a\nassert a() == 1\n")
        _write(self.root, "tests/test_b.py", "from core.b import b\nassert b() == 1\n")
        _write(self.root, "tests/test_mid.py", "from core.b import b\nassert b() == 1\n")
        _write(self.root, "tests/test_native.py", "import bpy\nassert bpy is not None\n")
        _write(self.root, "baselines/ci_regression_weights.json", json.dumps({
            "default_seconds": 0.14,
            "seconds": {"tests/test_a.py": 0.2, "tests/test_b.py": 5.0,
                        "tests/test_mid.py": 1.5, "tests/test_native.py": 0.1},
        }))
        self.snap = RF.build_snapshot(self.root, use_cache=False)
        self.schedule = SS.build_shadow_schedule(self.snap, ["core/b.py"])

    def tearDown(self):
        self._tmp.cleanup()

    def test_schedule_records_fast_threshold_param(self):
        self.assertEqual(self.schedule["params"]["fast_threshold_s"], SS.FAST_THRESHOLD_S)
        self.assertEqual(self.schedule["layers"]["L0"]["tests"], ["tests/test_a.py"])
        self.assertEqual(self.schedule["layers"]["L1"]["tests"],
                         ["tests/test_b.py", "tests/test_mid.py"])
        self.assertEqual(self.schedule["layers"]["L3"]["tests"],
                         ["tests/test_a.py", "tests/test_b.py", "tests/test_mid.py"])

    def test_attribution_explains_each_layer_miss_and_first_catching_layer(self):
        actual = {
            "executed": ["tests/test_a.py", "tests/test_b.py", "tests/test_mid.py",
                         "tests/test_native.py"],
            "failed": ["tests/test_b.py", "tests/test_mid.py", "tests/test_native.py"],
            "duration_s": 7.0,
        }
        doc = SS.compare_shadow_and_actual(self.schedule, actual)
        attr = doc["failure_attribution"]
        self.assertTrue(attr["evaluable"])
        self.assertEqual(attr["failed_count"], 3)
        by_test = {item["test"]: item for item in attr["tests"]}
        # 重型测试：L0 因资源分级漏检，L1 直接依赖命中
        b = by_test["tests/test_b.py"]
        self.assertEqual(b["first_catching_layer"], "L1")
        self.assertEqual(b["miss_reasons"], {"L0": "heavy_resource_class"})
        self.assertEqual(b["miss_reason_text"], {"L0": "资源等级为 heavy"})
        self.assertEqual(b["resource_class"], "heavy")
        # 轻量但慢于快测阈值：L0 仅因阈值漏检，提高阈值即可覆盖
        mid = by_test["tests/test_mid.py"]
        self.assertEqual(mid["first_catching_layer"], "L1")
        self.assertEqual(mid["miss_reasons"], {"L0": "above_fast_threshold"})
        self.assertEqual(mid["estimated_duration_s"], 1.5)
        # 原生 Blender 测试：L0/L3 因环境漏检，L1/L2 因未依赖变更漏检，仅 L4 覆盖
        native = by_test["tests/test_native.py"]
        self.assertEqual(native["first_catching_layer"], "L4")
        self.assertEqual(native["catching_layers"], ["L4"])
        self.assertEqual(native["miss_reasons"], {
            "L0": "requires_blender", "L1": "not_direct_dependency",
            "L2": "not_in_affected_tests", "L3": "requires_blender",
        })
        self.assertTrue(native["requires_blender"])
        # 各层漏检原因计数落到层与汇总两处
        self.assertEqual(doc["layers"]["L0"]["failure_miss_reasons"], {
            "heavy_resource_class": 1, "above_fast_threshold": 1, "requires_blender": 1})
        self.assertEqual(doc["layers"]["L1"]["failure_miss_reasons"],
                         {"not_direct_dependency": 1})
        self.assertEqual(doc["layers"]["L3"]["failure_miss_reasons"],
                         {"requires_blender": 1})
        self.assertEqual(attr["reason_counts"]["L2"], {"not_in_affected_tests": 1})

    def test_l0_threshold_sensitivity_simulates_cost_without_changing_layers(self):
        actual = {
            "executed": ["tests/test_a.py", "tests/test_b.py", "tests/test_mid.py",
                         "tests/test_native.py"],
            "failed": ["tests/test_b.py", "tests/test_mid.py", "tests/test_native.py"],
            "duration_s": 7.0,
        }
        doc = SS.compare_shadow_and_actual(self.schedule, actual)
        sens = doc["failure_attribution"]["l0_threshold_sensitivity"]
        self.assertEqual(sens["current_fast_threshold_s"], 0.75)
        rows = {row["fast_threshold_s"]: row for row in sens["candidates"]}
        self.assertEqual(sorted(rows), [0.75, 1.5])
        cur = rows[0.75]
        self.assertEqual(cur["test_count"], 1)
        self.assertEqual(cur["covered_failures"], 0)
        self.assertEqual(cur["added_tests_vs_current"], 0)
        self.assertEqual(cur["added_cost_s_vs_current"], 0.0)
        raised = rows[1.5]
        self.assertEqual(raised["test_count"], 2)
        self.assertEqual(raised["covered_failures"], 1)
        self.assertEqual(raised["failure_misses"],
                         ["tests/test_b.py", "tests/test_native.py"])
        self.assertFalse(raised["covers_all_failures"])
        self.assertEqual(raised["added_tests_vs_current"], 1)
        self.assertEqual(raised["added_cost_s_vs_current"], 1.5)
        # 重型与需 Blender 的失败测试无法靠阈值覆盖
        self.assertIsNone(sens["min_threshold_to_cover_all_failures_s"])
        self.assertEqual(sens["blocking_tests"], [
            {"test": "tests/test_b.py", "reason": "heavy_resource_class"},
            {"test": "tests/test_native.py", "reason": "requires_blender"},
        ])
        # 只是模拟：原层集合与计数没有变化
        self.assertEqual(doc["layers"]["L0"]["count"], 1)
        self.assertEqual(doc["layers"]["L0"]["tests"] if "tests" in doc["layers"]["L0"]
                         else self.schedule["layers"]["L0"]["tests"], ["tests/test_a.py"])

    def test_threshold_sensitivity_reports_min_threshold_when_only_light_slow_failed(self):
        actual = {
            "executed": ["tests/test_a.py", "tests/test_b.py", "tests/test_mid.py",
                         "tests/test_native.py"],
            "failed": ["tests/test_mid.py"],
            "duration_s": 7.0,
        }
        doc = SS.compare_shadow_and_actual(self.schedule, actual)
        sens = doc["failure_attribution"]["l0_threshold_sensitivity"]
        self.assertEqual(sens["min_threshold_to_cover_all_failures_s"], 1.5)
        self.assertEqual(sens["blocking_tests"], [])
        raised = [r for r in sens["candidates"] if r["fast_threshold_s"] == 1.5][0]
        self.assertTrue(raised["covers_all_failures"])
        self.assertEqual(raised["failure_misses"], [])

    def test_no_failures_marks_attribution_not_evaluable(self):
        actual = {
            "executed": ["tests/test_a.py", "tests/test_b.py", "tests/test_mid.py",
                         "tests/test_native.py"],
            "failed": [],
            "duration_s": 7.0,
        }
        doc = SS.compare_shadow_and_actual(self.schedule, actual)
        attr = doc["failure_attribution"]
        self.assertFalse(attr["evaluable"])
        self.assertEqual(attr["tests"], [])
        self.assertIsNone(attr["l0_threshold_sensitivity"])
        self.assertEqual(doc["layers"]["L0"]["failure_miss_reasons"], {})

    def test_summary_markdown_renders_attribution_and_sensitivity(self):
        actual = {
            "executed": ["tests/test_a.py", "tests/test_b.py", "tests/test_mid.py",
                         "tests/test_native.py"],
            "failed": ["tests/test_b.py", "tests/test_mid.py"],
            "duration_s": 7.0,
        }
        doc = SS.compare_shadow_and_actual(self.schedule, actual)
        md = SS.render_summary_markdown(doc)
        self.assertIn("### 失败漏检归因", md)
        self.assertIn("`tests/test_b.py`（估算 5.0s）：首次命中 L1；"
                      "低层漏检：L0=heavy_resource_class（资源等级为 heavy）", md)
        self.assertIn("L0=above_fast_threshold（估算耗时超过快测阈值）", md)
        self.assertIn("L0 快测阈值敏感性", md)
        self.assertIn("| 1.5 | 2 | 1.7 | 1/2 | +1 | +1.5 |", md)
        self.assertIn("无法靠提高阈值进入 L0：heavy_resource_class", md)
        partial = SS.compare_shadow_and_actual(self.schedule, {
            "executed": actual["executed"], "failed": ["tests/test_mid.py"],
            "duration_s": 7.0,
        })
        md2 = SS.render_summary_markdown(partial)
        self.assertIn("| 1.5 | 2 | 1.7 | 1/1 | +1 | +1.5 |", md2)
        self.assertIn("最小阈值：1.5s", md2)


if __name__ == "__main__":
    unittest.main()
