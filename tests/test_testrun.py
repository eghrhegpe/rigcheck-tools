# -*- coding: utf-8 -*-
"""test_testrun_notest.py — testrun 的「判据跑没跑」钉子（2026-12-11）。

背景（本轮实测）：92 个 `test_*.py` 的判据全在 `main()` 里，多为
`def main(): …assert…` + `if __name__ == "__main__": main()` 两段式。
CI 的 `unittest discover` 找不到用例、`testrun` 报 `PASS_INLINE n=0` —— 两边都绿，
一条断言没跑。`core/verdict.py` 的唯一测试 `test_verdict.py` 就是其中之一。

钉三件事：
1. `main()` 里的判据必须真跑（含「main→check_all→assert」这种两跳）；
2. 模块级有判据的不许退回子进程重跑（那些文件带副作用：起 serve / 写盘）；
3. 一条判据都没有的判 `NOTEST`，且**新增**的 NOTEST 判红（存量 47 个进基线）。
"""
import os
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.ci import testrun as T  # noqa: E402
from infrastructure.registry import blender_path  # noqa: E402


def _mk(td, name, body):
    p = Path(td, name)
    p.write_text(body, encoding="utf-8")
    return p


MAIN_PASS = "def main():\n    assert 1 == 1\n\nif __name__ == '__main__':\n    main()\n"
MAIN_FAIL = "def main():\n    assert 0, 'boom'\n\nif __name__ == '__main__':\n    main()\n"
MAIN_VIA_HELPER = ("def check_all():\n    assert 1 == 1\n\n"
                   "def main():\n    check_all()\n\n"
                   "if __name__ == '__main__':\n    main()\n")
MOD_LEVEL = "assert 1 == 1\n"
NOTHING = "print('只是打印，不是测试')\n"


class JudgementCounts(unittest.TestCase):
    def test_main_guard_via_helper_is_counted(self):
        with tempfile.TemporaryDirectory() as td:
            mod_n, main_n = T._judgement_counts(_mk(td, "t.py", MAIN_VIA_HELPER))
            self.assertEqual(mod_n, 0)
            self.assertGreater(main_n, 0)        # 具体条数会随「调用也算入口」的口径变，不钉死

    def test_module_level_is_already_run(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(T._judgement_counts(_mk(td, "t.py", MOD_LEVEL)), (1, 0))

    def test_nothing_counts_zero(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertEqual(T._judgement_counts(_mk(td, "t.py", NOTHING)), (0, 0))


class ScriptFailureEvidence(unittest.TestCase):
    def _run(self, body):
        with tempfile.TemporaryDirectory() as td:
            return T._run_script(_mk(td, "failure.py", body), timeout=10)

    def test_stderr_is_not_hidden_by_stdout_summary(self):
        result = self._run(
            'import sys\nprint("looks fine")\n'
            'print("real cause", file=sys.stderr)\nraise SystemExit(1)\n')
        self.assertEqual((result["status"], result["mode"]), ("FAIL", "script"))
        self.assertEqual(result["detail"], ["real cause", "looks fine"])

    def test_stdout_only_failure_retains_its_summary(self):
        result = self._run('print("stdout only")\nraise SystemExit(1)\n')
        self.assertEqual(result["detail"], ["stdout only"])

    def test_failure_detail_is_bounded_and_deduplicated(self):
        result = self._run(
            'import sys\nprint("x" * 220)\n'
            'print("x" * 220, file=sys.stderr)\nraise SystemExit(1)\n')
        self.assertEqual(result["detail"], ["x" * 160])


class RunFileSemantics(unittest.TestCase):
    def _run(self, body):
        with tempfile.TemporaryDirectory() as td:
            rep = []
            st = T.run_file(_mk(td, "t.py", body), rep)
            return st, rep[0] if rep else {}

    def test_main_judgement_actually_runs_and_fails(self):
        st, r = self._run(MAIN_FAIL)
        self.assertEqual(st, "FAIL")
        self.assertEqual(r.get("mode"), "main")

    def test_main_judgement_passes_with_nonzero_n(self):
        st, r = self._run(MAIN_PASS)
        self.assertEqual(st, "PASS")
        self.assertGreater(r.get("n", 0), 0)   # 不是 n=0 的假绿

    def test_no_judgement_is_notest(self):
        st, r = self._run(NOTHING)
        self.assertEqual(st, "NOTEST")

    def test_module_level_is_inline_not_rerun(self):
        st, r = self._run(MOD_LEVEL)
        self.assertEqual(st, "PASS_INLINE")

    def test_unittest_all_skipped_is_env_not_pass(self):
        body = ("import unittest\n"
                "class T(unittest.TestCase):\n"
                "    def test_x(self):\n"
                "        self.skipTest('缺 fixture，测试前提不成立')\n")
        st, r = self._run(body)
        self.assertEqual(st, "ENV")
        self.assertIn("全部跳过", r.get("why", ""))

    def test_unittest_partial_skip_keeps_pass_and_records_skipped(self):
        body = ("import unittest\n"
                "class T(unittest.TestCase):\n"
                "    def test_ok(self):\n"
                "        self.assertTrue(True)\n"
                "    def test_skip(self):\n"
                "        self.skipTest('缺料')\n")
        st, r = self._run(body)
        self.assertEqual(st, "PASS")
        self.assertEqual(r.get("n"), 2)
        self.assertTrue(r.get("skipped"))
        self.assertGreater(r.get("n", 0), 0)


class FunctionExecutionCoverage(unittest.TestCase):
    def test_function_lane_requires_execution_for_pass(self):
        fixture = "def test_fixture(tmp_path):\n    assert tmp_path.exists()\n"
        bpy = "def test_bpy():\n    raise ImportError(\"No module named 'bpy'\")\n"
        skip = "import unittest\ndef test_skip():\n    raise unittest.SkipTest('缺料')\n"
        succeeds = "def test_ok():\n    assert True\n"
        broken = "def test_broken():\n    assert False, 'broken'\n"
        scenarios = (
            ("unsupported fixture", fixture, "FAIL", 0),
            ("fixture and explicit skip", fixture + skip, "FAIL", 0),
            ("only missing bpy", bpy, "SKIP", 0),
            ("bpy plus explicit skip", bpy + skip, "ENV", 0),
            ("only explicit skip", skip, "ENV", 0),
            ("one passed and one skipped", succeeds + skip, "PASS", 1),
            ("real failure plus skip", broken + skip, "FAIL", 0),
            ("one passed plus configured fixture", succeeds + fixture, "PASS", 1),
        )
        for label, body, status, count in scenarios:
            with self.subTest(label=label), tempfile.TemporaryDirectory() as td:
                report = []
                actual = T.run_file(_mk(td, "t.py", body), report)
                self.assertEqual(actual, status, report)
                self.assertEqual(report[0]["n"], count, report)
                if status == "PASS":
                    self.assertTrue(report[0]["skipped"], report)
                if label == "unsupported fixture":
                    self.assertIn(("test_fixture", "needs fixture"), report[0]["detail"])


class NotestBaseline(unittest.TestCase):
    def test_new_notest_is_flagged(self):
        old = T.NOTEST_BASELINE
        with tempfile.TemporaryDirectory() as td:
            base = Path(td, "base.txt")
            base.write_text("# 注释\nknown.py\n", encoding="utf-8")
            T.NOTEST_BASELINE = base
            try:
                rep = [{"file": "known.py", "status": "NOTEST"},
                       {"file": "brand_new.py", "status": "NOTEST"},
                       {"file": "ok.py", "status": "PASS"}]
                self.assertEqual(T.unbaselined_notest(rep), ["brand_new.py"])
            finally:
                T.NOTEST_BASELINE = old

    def test_repo_baseline_has_no_duplicates_or_missing_files(self):
        names = [l.strip() for l in T.NOTEST_BASELINE.read_text(encoding="utf-8").splitlines()
                 if l.strip() and not l.startswith("#")]
        self.assertEqual(len(names), len(set(names)))
        missing = [n for n in names if not (HERE / n).exists()]
        self.assertEqual(missing, [], f"基线里的文件已不存在：{missing}")


ENV_FAIL = ("def main():\n"
            "    open('/x/.work/trials/t3_features/b1.obj')\n\n"
            "if __name__ == '__main__':\n"
            "    main()\n")
SWEEP_MAIN = ("def t_a():\n    assert 1\n\ndef t_b():\n    assert 2\n\n"
              "if __name__ == '__main__':\n    raise SystemExit(sweep(globals()))\n")
LOOP_MAIN = ("CASES = [1, 2]\n\ndef main():\n    for c in CASES:\n        assert c\n\n"
             "if __name__ == '__main__':\n    main()\n")


class EnvAndLoops(unittest.TestCase):
    """缺本机件 → ENV（不许混成 FAIL，也不许静默 PASS）；main 里有循环 → 不许判 NOTEST。"""

    def test_missing_work_fixture_is_env(self):
        with tempfile.TemporaryDirectory() as td:
            rep = []
            st = T.run_file(_mk(td, "t.py", ENV_FAIL), rep)
            self.assertEqual(st, "ENV")
            self.assertIn(".work/", rep[0].get("why", ""))

    def test_sweep_globals_counts_as_live(self):
        """第三种约定：testkit.sweep(globals()) 扫全模块（test_body_meter 的 t_* 就靠它）。"""
        with tempfile.TemporaryDirectory() as td:
            self.assertNotEqual(T._judgement_counts(_mk(td, "t.py", SWEEP_MAIN)), (0, 0))

    def test_main_loop_counts_as_live(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertNotEqual(T._judgement_counts(_mk(td, "t.py", LOOP_MAIN)), (0, 0))

    def _via_blender(self, rc, out):
        fake = mock.Mock(returncode=rc, stdout=out, stderr="")
        fake_blender = "/fake/blender"  # noqa: B2 测试桩路径，不是真实安装位
        with mock.patch.object(blender_path, "try_find", return_value=fake_blender), \
             mock.patch.object(blender_path, "blender_argv", return_value=["blender"]), \
             mock.patch.object(T, "run_capture", return_value=fake):
            rep = []
            st = T._run_via_blender(HERE / "fake_test.py", rep, 10)
        return st, rep[0]

    def test_blender_skip_marker_is_env_not_fail(self):
        st, r = self._via_blender(0, "跳过（不算通过）：未给 EYEDIAG_BLEND")
        self.assertEqual(st, "ENV")
        self.assertIn("拒绝算通过", r.get("why", ""))

    def test_blender_missing_fixture_rc2_is_env(self):
        st, r = self._via_blender(2, "跳过（不算通过）：文件不存在 /x/.work/foo.blend")
        self.assertEqual(st, "ENV")

    def test_blender_real_failure_stays_fail(self):
        st, r = self._via_blender(2, "Traceback (most recent call last):\nRuntimeError: boom")
        self.assertEqual(st, "FAIL")
        self.assertTrue(r.get("detail"))

    def test_zero_coverage_glb_is_env(self):
        self.assertIn("GLB", T._env_missing("一件 GLB 侧报告都没读到 —— 本测试零覆盖（R38-F64）"))

    def test_missing_bpy_is_env(self):
        self.assertIn("bpy", T._env_missing("ModuleNotFoundError: No module named 'bpy'"))
        self.assertIn("bpy", T._env_missing("缺 bpy：bone_inside 是 Blender 侧脚本"))

    def test_self_declared_skip_is_env(self):
        self.assertIn("跳过", T._env_missing("· 本机无生成源 OBJ，真读数层跳过（不算通过）"))

    def test_env_missing_ignores_unrelated_missing_file(self):
        self.assertEqual(T._env_missing("FileNotFoundError: No such file or directory: '/tmp/x'"), "")
        self.assertIn("/.work/", T._env_missing("No such file or directory: '/a/.work/b.json'"))
        # 只有主仓根裸 `/asset.json` 才算缺料；别的路径里同名文件不能误判
        self.assertEqual(T._env_missing("PermissionError: [Errno 13] '/tmp/tmp123_kernels/asset.json'"), "")
        self.assertIn("/asset.json", T._env_missing("FileNotFoundError: '/asset.json'"))


class HelpText(unittest.TestCase):
    """`--help` 必须能跑：help 字符串走 argparse 的 % 格式化，
    正文里有一个裸 `%`（「占全量 66% 耗时」）就让整条 help 抛 ValueError——
    12-12 实测 `python3 testrun.py --help` 直接 traceback，连用法都看不到。"""

    def test_help_exits_zero(self):
        import subprocess
        r = subprocess.run([sys.executable, str(HERE / "infrastructure" / "ci" / "testrun.py"), "--help"],
                           capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr[-500:])
        self.assertIn("--jobs", r.stdout)


class SnapshotFixtures(unittest.TestCase):
    """5 个测试的 .work 快照已入库（100KB）；删了它们，那 5 个测试会在没有 .work 的机器上红。"""

    WANT = ("tripo_image_mode_2026-12-09/rig_bone_census.json",
            "tripo_image_mode_2026-12-09/attach_bones.json",
            "tripo_image_mode_2026-12-09/knee_rebind/knee_warp.json",
            "tripo_image_mode_2026-12-09/knee_rebind/rig_health.json",
            "rig_attach_rename_2026-12-09/orgprop.json",
            "rig_attach_rename_2026-12-09/landmark.json")

    def test_fixtures_present(self):
        base = HERE / "fixtures" / "snapshots"
        missing = [w for w in self.WANT if not (base / w).exists()]
        self.assertEqual(missing, [], f"夹具缺失：{missing}")


class IsolatedRoundTrip(unittest.TestCase):
    """_run_isolated 的临时 JSON 是 UTF-8：Windows 中文 locale 不能按 GBK 读回来。"""

    def test_non_ascii_report_reads_as_utf8(self):
        with tempfile.TemporaryDirectory() as td:
            p = _mk(td, "t_裙.py", MAIN_PASS)
            rep = T._run_isolated(p, timeout=60)
            self.assertEqual(rep.get("status"), "PASS", rep)
            self.assertEqual(rep.get("file"), "t_裙.py")


class TimeoutDiagnostics(unittest.TestCase):
    """超时不能只留一句 >90s：至少指出卡在哪个阶段、哪个函数、排队多久。"""

    def test_isolated_timeout_reports_phase_and_stuck_function(self):
        with tempfile.TemporaryDirectory() as td:
            p = _mk(td, "t_hang.py",
                    "import time\n\ndef test_hang():\n    time.sleep(6)\n")
            rep = T._run_isolated(p, timeout=2.5)
        self.assertEqual(rep.get("status"), "TIMEOUT", rep)
        d = rep.get("diag") or {}
        self.assertEqual(d.get("phase"), "import_done", d)
        self.assertEqual(d.get("suspected_bottleneck"), "test_execution", d)
        stack = " ".join(d.get("stack_excerpt") or [])
        self.assertIn("test_hang", stack, d)

    def test_jobs_report_queue_wait_per_file(self):
        import contextlib
        import io
        import json
        import time
        with tempfile.TemporaryDirectory() as td:
            paths = [_mk(td, f"test_{i}.py", "def test_ok():\n    assert True\n")
                     for i in range(3)]
            out_json = Path(td) / "out.json"

            def fake(_path, _timeout):
                time.sleep(0.12)
                return {"file": _path.name, "status": "PASS", "n": 1}

            with mock.patch.object(T, "_run_isolated", side_effect=fake), \
                    mock.patch.object(T, "is_script_style", return_value=False), \
                    mock.patch.object(sys, "argv",
                                      ["testrun.py", "--jobs", "2", "--json", str(out_json)]
                                      + [str(p) for p in paths]), \
                    contextlib.redirect_stdout(io.StringIO()):
                rc = T.main()
            self.assertEqual(rc, 0)
            rows = json.loads(out_json.read_text(encoding="utf-8"))["report"]
            self.assertEqual(len(rows), 3)
            self.assertTrue(all("_queue_s" in r and r["_queue_s"] >= 0 for r in rows), rows)
            self.assertGreater(max(r["_queue_s"] for r in rows), 0.03, rows)

    def test_parallel_order_longest_weight_first_then_name(self):
        paths = [T.ROOT / "tests" / "test_fast.py", T.ROOT / "tests" / "test_slow.py",
                 T.ROOT / "tests" / "test_tie_a.py", T.ROOT / "tests" / "test_tie_b.py"]
        got = T._parallel_order(paths, weights={
            "tests/test_fast.py": 0.5, "tests/test_slow.py": 9.0,
            "tests/test_tie_a.py": 2.0, "tests/test_tie_b.py": 2.0})
        self.assertEqual([p.name for p in got],
                         ["test_slow.py", "test_tie_a.py", "test_tie_b.py", "test_fast.py"])

    def test_parallel_order_tolerates_missing_or_invalid_weights(self):
        paths = [T.ROOT / "tests" / "test_b.py", T.ROOT / "tests" / "test_a.py"]
        got = T._parallel_order(paths, weights={"tests/test_b.py": -1, "tests/test_a.py": "bad"})
        self.assertEqual([p.name for p in got], ["test_a.py", "test_b.py"])


if __name__ == "__main__":
    unittest.main()
