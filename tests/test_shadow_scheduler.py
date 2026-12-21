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
        self.assertEqual(pa["failure_rate"], 0.25)
        self.assertEqual(pa["timeout_seconds"], 30)
        self.assertTrue(pa["history_backed"])
        pb = profiles["tests/test_b.py"]
        self.assertEqual(pb["duration_p50"], 5.0)
        self.assertIsNone(pb["failure_rate"])
        self.assertIsNone(pb["timeout_seconds"])
        self.assertFalse(pb["history_backed"])
        self.assertEqual(pb["resource_class"], "heavy")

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
            "required": ["tests/test_a.py", "tests/test_slow.py"],
            "failed": ["tests/test_slow.py"],
            "duration_s": 6.2,
        }
        cmp = SS.compare_shadow_and_actual(schedule, actual, root=self.root)
        self.assertTrue(cmp["official_coverage_unchanged"])
        self.assertEqual(cmp["coverage_recall"]["L2"], 1.0)
        self.assertEqual(cmp["coverage_recall"]["L0"], 0.5)
        self.assertEqual(cmp["layers"]["L0"]["failure_misses"], ["tests/test_slow.py"])
        self.assertEqual(cmp["layers"]["L2"]["missing_required"], [])
        self.assertEqual(cmp["actual"]["failed_count"], 1)

    def test_compare_accepts_testrun_report_basenames(self):
        schedule = SS.build_shadow_schedule(self.snap, ["core/a.py"])
        cmp = SS.compare_shadow_and_actual(schedule, {"report": [
            {"file": "test_a.py", "status": "PASS"},
            {"file": "test_b.py", "status": "FAIL"},
        ]}, root=self.root)
        self.assertEqual(cmp["actual"]["executed_count"], 2)
        self.assertEqual(cmp["actual"]["failed_count"], 1)
        self.assertEqual(cmp["layers"]["L1"]["failure_misses"], ["tests/test_b.py"])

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


if __name__ == "__main__":
    unittest.main()
