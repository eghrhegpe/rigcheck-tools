"""Contracts for parallel CI coverage, with negative controls."""
import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from infrastructure.ci import testrun
from core import ci_regression as ci


class TestSharding(unittest.TestCase):
    def test_balanced_and_deterministic(self):
        paths = [f"tests/test_{i}.py" for i in range(25)]
        weights = {p: 7 for p in paths[:9]}
        groups = ci.split(paths, weights)
        self.assertEqual(groups, ci.split(paths[::-1], weights))
        self.assertCountEqual(sum(groups, []), paths)
        clocks = [sum(weights.get(p, 1) for p in g) for g in groups]
        self.assertLessEqual(max(clocks) - min(clocks), 1)

    def test_profiles_never_drop_new_or_unmeasured_files(self):
        paths = ["tests/test_xatlas_pack.py", "test_new_foo.py",
                 "tests/test_code_index.py", "tests/test_evidence_summary.py"]
        self.assertCountEqual(sum(ci.plan(ROOT, paths), []), paths)

    def test_live_tree_checks_stay_in_exactly_one_required_ci_shard(self):
        paths = ci.discover(ROOT)
        groups, native = ci.lane_plan(ROOT, paths)
        for name in ("test_path_architecture_live.py", "test_toollint_family_live.py"):
            rel = f"tests/{name}"
            self.assertNotIn(rel, native)
            self.assertEqual(sum(group.count(rel) for group in groups), 1, rel)

    def test_quick_only_runs_units_even_with_external_heavy_list(self):
        units = "test_path_architecture.py"
        live = ["test_path_architecture_live.py", "test_toollint_family_live.py"]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tests = root / "tests"
            tests.mkdir()
            for name in [units, *live]:
                (tests / name).write_text("def test_case(): assert True\n", encoding="utf-8")
            baseline = root / "testrun_baseline.json"
            baseline.write_text('{"heavy": ["test_unrelated.py"]}', encoding="utf-8")
            def passed(path, _timeout):
                return {"file": path.name, "status": "PASS", "n": 1}
            for flags, wanted in (([], [units, *live]), (["--quick"], [units])):
                out = io.StringIO()
                with self.subTest(flags=flags), contextlib.redirect_stdout(out), \
                        patch.object(testrun, "ROOT", root), patch.object(testrun, "BASELINE", baseline), \
                        patch.object(sys, "argv", ["testrun.py", *flags, units, *live]), \
                        patch.object(testrun, "_run_isolated", side_effect=passed) as runner:
                    self.assertEqual(testrun.main(), 0)
                    self.assertEqual([call.args[0].name for call in runner.call_args_list], wanted)
                if flags:
                    self.assertTrue(all(name in out.getvalue() for name in live), out.getvalue())

    def test_summary_fails_closed(self):
        paths = ["tests/test_a.py", "tests/test_b.py", "test_c.py"]
        pins = {k: "a" * 40 for k in ci.ROLES}
        reports = {}
        for n, p in enumerate(paths, 1):
            reports[n] = ({"shard": n, "count": 3, "expected": [p],
                           "report": [{"path": p, "status": "PASS", "_secs": 1}],
                           "notest_new": []}, pins)
        self.assertEqual(ci.verify(paths, pins, reports)["PASS"], 3)
        for problem in ("missing", "wrong_PIN", "duplicate", "timeout", "new_env"):
            with self.subTest(problem=problem):
                rs = copy.deepcopy(reports)
                if problem == "missing":
                    del rs[2]
                elif problem == "wrong_PIN":
                    rs[2][1]["tools"] = "b" * 40
                elif problem == "duplicate":
                    rs[2][0]["report"][0]["path"] = paths[0]
                elif problem == "timeout":
                    rs[2][0]["report"][0]["status"] = "TIMEOUT"
                else:
                    rs[2][0]["report"][0].update(status="ENV", why="missing input")
                with self.assertRaises(ValueError):
                    ci.verify(paths, pins, rs)

    def test_native_blender_lane_fails_closed_without_loosening_legacy_gate(self):
        paths = ["tests/test_a.py", "tests/test_b.py", "test_c.py"]
        native = list(ci.NATIVE_BLENDER_TESTS)
        self.assertIn("tests/test_anim_defect_sweep.py", native)
        for must in ("tests/test_anim_gait_blender.py", "tests/test_bind_gate_blender.py",
                     "tests/test_bind_probe_deform.py", "tests/test_bind_flow_blender.py",
                     "tests/test_bind_views_blender.py"):
            self.assertIn(must, native)
            self.assertNotIn(Path(must).name, ci.BASELINE_ENV)
            self.assertNotIn(Path(must).name, ci.BASELINE_BPY)
        expected = paths + native
        groups, assigned = ci.lane_plan(ROOT, expected)
        self.assertCountEqual(sum(groups, []) + assigned, expected)
        self.assertEqual(assigned, native)
        pins = {k: "a" * 40 for k in ci.ROLES}
        reports = {i: ({"shard": i, "count": 3, "expected": [p],
                        "report": [{"path": p, "status": "PASS"}]}, pins)
                   for i, p in enumerate(paths, 1)}
        receipt = ({"lane": "native-blender", "blender_version": "4.3.2", "expected": native,
                    "report": [{"path": p, "status": "PASS", "n": 1} for p in native]}, pins)
        self.assertEqual(ci.verify(expected, pins, reports, native=receipt)["PASS"], len(expected))
        for problem in ("missing", "duplicate", "zero", "unittest_skip", "env", "wrong_pin", "unknown_host"):
            with self.subTest(problem=problem):
                rs, rc = copy.deepcopy((reports, receipt))
                if problem == "missing":
                    rc[0]["report"].pop()
                elif problem == "duplicate":
                    rs[1][0]["report"].append(dict(rc[0]["report"][0]))
                    rs[1][0]["expected"].append(native[0])
                elif problem == "zero":
                    rc[0]["report"][0]["n"] = 0
                elif problem == "unittest_skip":
                    rc[0]["report"][0].update(n=2, unittest_skips=1)
                elif problem == "env":
                    rc[0]["report"][0]["status"] = "ENV"
                elif problem == "wrong_pin":
                    rc[1]["assets"] = "b" * 40
                else:
                    rc[0].pop("blender_version")
                with self.assertRaises(ValueError):
                    ci.verify(expected, pins, rs, native=rc)

    def test_report_records_partial_unittest_skip(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "test_mixed_native_contract.py"
            source.write_text(
                "import unittest\n"
                "class Mixed(unittest.TestCase):\n"
                "    def test_pure(self): self.assertTrue(True)\n"
                "    @unittest.skip('Blender case not executed')\n"
                "    def test_native(self): pass\n",
                encoding="utf-8",
            )
            rows = []
            self.assertEqual(testrun.run_file(source, rows), "PASS")
            self.assertEqual(rows[0]["n"], 2)
            self.assertEqual(rows[0]["unittest_skips"], 1)

    def test_misspelled_target_and_timeout_are_nonzero(self):
        missing = "test_intentionally_missing_ci_contract"
        with patch.object(sys, "argv", ["testrun.py", missing]):
            self.assertEqual(testrun.main(), 2)
        with tempfile.TemporaryDirectory() as tmp:
            result = Path(tmp) / "result.json"
            report = {"file": "test_ci_regression.py", "status": "TIMEOUT", "n": 0, "why": ">1s"}
            with patch.object(sys, "argv", ["testrun.py", "test_ci_regression", "--json", str(result)]), \
                    patch.object(testrun, "_run_isolated", return_value=report):
                self.assertEqual(testrun.main(), 2)
            self.assertEqual(json.loads(result.read_text())["tally"]["TIMEOUT"], 1)


class TestSelectShardDirs(unittest.TestCase):
    def _mk(self, root: Path, names):
        for n in names:
            (root / n).mkdir(parents=True)
        (root / "not-a-dir.txt").write_text("x", encoding="utf-8")
        (root / "regression-1-9").mkdir(parents=True)   # 非法分片号，忽略

    def test_rerun_picks_latest_attempt_not_above_current(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._mk(root, ["regression-1-1", "regression-1-2", "regression-1-3",
                            "regression-1-native-blender",
                            "regression-2-2", "regression-9-2"])
            got = ci.select_shard_dirs(root, attempt=2)
            self.assertEqual(set(got), {"1", "2", "3", "native-blender"})
            self.assertEqual(got["2"][0], 2)
            self.assertEqual(got["2"][1].name, "regression-2-2")
            self.assertEqual(got["1"][1].name, "regression-1-1")
            self.assertEqual(got["native-blender"][1].name, "regression-1-native-blender")
            # 当前 attempt=1：attempt 2 的报告不可见，回落到 attempt 1 的同分片报告
            got1 = ci.select_shard_dirs(root, attempt=1)
            self.assertEqual(got1["2"][1].name, "regression-1-2")
            # 未指定上限：取所有目录里的最大 attempt（attempt 9 属于另一轮未来尝试）
            (root / "regression-9-2").rmdir()
            got_any = ci.select_shard_dirs(root)
            self.assertEqual(got_any["2"][1].name, "regression-2-2")
        # 分片只在更大 attempt 出现时，小 attempt 视角下必须判缺失，不得越权取用
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "regression-2-2").mkdir(parents=True)
            self.assertEqual(ci.select_shard_dirs(root, attempt=1), {})

    def test_first_attempt_run_and_missing_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._mk(root, ["regression-1-1", "regression-1-2", "regression-1-3",
                            "regression-1-native-blender"])
            got = ci.select_shard_dirs(root, attempt=1)
            self.assertEqual({k: v[0] for k, v in got.items()},
                             {"1": 1, "2": 1, "3": 1, "native-blender": 1})
        self.assertEqual(ci.select_shard_dirs(Path("/nonexistent/ci-reports-xyz")), {})


class TimeoutHeadroom(unittest.TestCase):
    """实测耗时接近默认单测超时的用例必须有足够余量（防机器抖动误判 TIMEOUT）。"""

    def test_measured_tests_keep_3x_timeout_margin(self):
        weights = json.loads((ROOT / "baselines" / "ci_regression_weights.json").read_text(encoding="utf-8"))
        default_timeout = 60   # testrun.py 里共享工作区并行的默认单测超时
        weak = []
        for rel, secs in (weights.get("seconds") or {}).items():
            if not isinstance(secs, (int, float)):
                continue
            name = Path(rel).name
            to = testrun.SLOW_TIMEOUT.get(name, default_timeout)
            if secs * 3 > to:
                weak.append(f"{name}: 实测 {secs}s / 超时 {to}s（余量不足 3x，请补 SLOW_TIMEOUT）")
        self.assertEqual(weak, [], "；".join(weak))

    def test_named_slow_timeouts_are_generous(self):
        for name, to in testrun.SLOW_TIMEOUT.items():
            self.assertGreaterEqual(to, 90, f"{name} 的超时 {to}s 低于 90s 底线")

    def test_native_lane_files_have_measured_weights(self):
        # 2026-12-21：native 24 件此前 0 条权重（按 0.14s 估算成 3.4s 假象），必须全部有实测值。
        weights = json.loads((ROOT / "baselines" / "ci_regression_weights.json").read_text(encoding="utf-8"))
        sec = weights.get("seconds") or {}
        missing = [p for p in ci.NATIVE_BLENDER_TESTS if p not in sec]
        self.assertEqual(missing, [], f"native 车道文件缺实测权重：{missing}")

    def test_native_lane_step_budget_covers_measured_total_with_margin(self):
        import yaml
        weights = json.loads((ROOT / "baselines" / "ci_regression_weights.json").read_text(encoding="utf-8"))
        sec = weights["seconds"]
        total = sum(sec[p] for p in ci.NATIVE_BLENDER_TESTS)
        wf = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
        job = wf["jobs"]["regression-native-blender"]
        steps = job["steps"]
        run_cap = [s.get("timeout-minutes") for s in steps
                   if s.get("name") == "Run native Blender CLI suites once"]
        self.assertEqual(len(run_cap), 1, "ci.yml 找不到 native 执行步骤")
        self.assertLessEqual(total * 1.5, run_cap[0] * 60,
                             f"native 实测合计 {total:.1f}s，步骤上限 {run_cap[0]}min 不足 1.5x 余量")
        self.assertLessEqual(run_cap[0], job["timeout-minutes"], "native 步骤超时超过 job 上限")


class BlenderLaneHygiene(unittest.TestCase):
    """2026-12-21 第二轮：分片车道没有锁版 Blender 时，可选 Blender 用例必须显式 SKIP。"""

    def test_optional_blender_test_lives_in_native_lane(self):
        self.assertIn("tests/test_uv_semantic_seam.py", ci.NATIVE_BLENDER_TESTS)
        self.assertNotIn("test_uv_semantic_seam.py", ci.BASELINE_ENV)

    def test_no_test_function_silently_returns_before_any_assertion(self):
        hits = []
        for path in sorted((ROOT / "tests").glob("test_*.py")):
            src = path.read_text(encoding="utf-8", errors="replace")
            hits.extend((path.name, fn, ln) for fn, ln in testrun.vacuous_return_sites(src))
        self.assertEqual(hits, [], f"测试函数首层条件裸 return 会静默空过：{hits[:5]}")

    def test_vacuous_return_is_recorded_as_skip_and_not_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "test_vacuous_contract.py"
            src.write_text(
                "def test_optional_thing():\n"
                "    if True:\n"
                "        return\n"
                "    assert False, 'never reached'\n"
                "def test_real():\n"
                "    assert 1 == 1\n",
                encoding="utf-8")
            rows = []
            status = testrun.run_file(src, rows)
            self.assertEqual(status, "PASS")
            self.assertEqual(rows[0]["n"], 1)
            self.assertTrue(any("vacuous" in str(s) for s in (rows[0]["skipped"] or [])), rows)


class WeightProfile(unittest.TestCase):
    """实测耗时 → 漂移告警与权重候选；不许把未测到的旧键或小噪声当漂移。"""

    def test_drift_flags_underestimated_and_unlisted_heavy_files(self):
        profile = {"default_seconds": 0.14, "seconds": {
            "tests/test_fast.py": 0.5, "tests/test_slow.py": 10.0}}
        measured = {"tests/test_fast.py": 0.6,          # 正常波动，忽略
                    "tests/test_slow.py": 40.0,         # 4x 且增量 30s → 漂移
                    "tests/test_new_heavy.py": 2.5,     # 未登记且 ≥1s → 漂移
                    "tests/test_new_tiny.py": 0.2}      # 未登记但很小 → 忽略
        rows = ci.weight_drift(profile, measured)
        self.assertEqual([(r[0], r[1], r[2]) for r in rows],
                         [("tests/test_slow.py", 10.0, 40.0),
                          ("tests/test_new_heavy.py", None, 2.5)])

    def test_candidate_merges_measured_prunes_stale_and_updates_meta(self):
        profile = {"meta": {"source_run": "1", "source_files": 2},
                   "default_seconds": 0.14,
                   "seconds": {"tests/test_a.py": 1.0, "tests/test_gone.py": 3.0}}
        cand = ci.weight_candidate(profile, {"tests/test_a.py": 1.234, "tests/test_b.py": 0.4},
                                   expected=["tests/test_a.py", "tests/test_b.py"],
                                   source_run="99")
        self.assertEqual(cand["seconds"], {"tests/test_a.py": 1.23, "tests/test_b.py": 0.4})
        self.assertNotIn("tests/test_gone.py", cand["seconds"])
        self.assertEqual(cand["meta"], {"source_run": "99", "source_files": 2})
        self.assertEqual(ci.plan(ROOT, ["tests/test_a.py"]), [["tests/test_a.py"], [], []])


if __name__ == "__main__":
    unittest.main()
