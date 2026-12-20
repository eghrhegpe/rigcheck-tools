# -*- coding: utf-8 -*-
"""test_fast_gate_all_py.py — `toollint --fast` 行级规则覆盖子目录 staged .py（2026-12-20）。

背景：上一轮把全层级 F821 接进 fast 后，其余 16 条行级规则仍只扫根级（`_diff_py`/`only=fileset`），
子目录里的死兜底 / 静默吞异常 / 无 with 的 open 等新增违规不会被提交期拦下。
本文件钉住：
  1. `_scan(only={"dir/x.py"})` 只解析指定相对路径（不会把别处的同名文件拉进来）；
  2. 规则的命中坐标对子目录文件返回相对路径；
  3. `run_fast` 对子目录「新增行」里的违规判 FAIL、对同文件未改动的存量违规不连坐。
"""
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import toollint  # noqa: E402
from infrastructure.lint import toollint_rules as T  # noqa: E402

_GIT_LEAK = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_COMMON_DIR",
             "GIT_CONFIG", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_COUNT",
             "GIT_NAMESPACE")


def _git(cwd: Path, *args):
    env = {k: v for k, v in os.environ.items() if k not in _GIT_LEAK}
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=str(cwd),
                          check=True, capture_output=True, text=True, env=env)


def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


class RelativePathRulesTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_scan_only_relative_path_does_not_pull_same_basename(self):
        _write(self.root, "tools/a.py", "x = 1\n")
        _write(self.root, "tests/a.py", "x = 1\n")
        got = [p.relative_to(self.root).as_posix() for p in T._scan(self.root, "*.py", {"tools/a.py"})]
        self.assertEqual(got, ["tools/a.py"])

    def test_dead_fallback_and_silent_except_report_relative_path(self):
        _write(self.root, "tools/x/mod.py",
               "def f(d, seq, cand):\n"
               "    try:\n"
               "        return seq[0] or cand[0]\n"
               "    except Exception:\n"
               "        pass\n")
        fb = T.check_dead_fallback(self.root, only={"tools/x/mod.py"})
        sb = T.check_silent_broad_except(self.root, only={"tools/x/mod.py"})
        self.assertTrue(fb and sb)
        self.assertEqual({h[0] for h in fb + sb}, {"tools/x/mod.py"})

    def test_only_relative_path_for_test_exit_and_open_encoding(self):
        _write(self.root, "tests/test_x.py",
               "if __name__ == \"__main__\":\n    print(1)\n")
        _write(self.root, "tools/x/io.py", "f = open('a.txt')\n")
        te = T.check_test_exit_code(self.root, only={"tests/test_x.py"})
        oe = T.check_open_no_encoding(self.root, only={"tools/x/io.py"})
        self.assertEqual([h[0] for h in te], ["tests/test_x.py"])
        self.assertEqual([h[0] for h in oe["new"]], ["tools/x/io.py"])


class StagedSubdirRunFastTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        _git(self.root, "init", "-q")
        # 初始提交：子目录文件里有一处存量违规（dead-fallback + silent broad except）
        _write(self.root, "tools/x/mod.py",
               "def f(d, seq, cand):\n"
               "    try:\n"
               "        return seq[0] or cand[0]\n"
               "    except Exception:\n"
               "        pass\n")
        _git(self.root, "add", "-A")
        _git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")

    def tearDown(self):
        self.td.cleanup()

    def _run_fast(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = toollint.run_fast(self.root, self.root)
        return rc, buf.getvalue()

    def test_clean_append_does_not_inherit_legacy_violation(self):
        _write(self.root, "tools/x/mod.py",
               "def f(d, seq, cand):\n"
               "    try:\n"
               "        return seq[0] or cand[0]\n"
               "    except Exception:\n"
               "        pass\n"
               "\n\ndef g():\n"
               "    return 1\n")
        _git(self.root, "add", "tools/x/mod.py")
        rc, out = self._run_fast()
        self.assertEqual(rc, 0, out)
        self.assertIn("dead-fallback：0", out)
        self.assertIn("silent-broad-except：0", out)

    def test_new_violation_in_subdir_blocks(self):
        _write(self.root, "tools/x/mod.py",
               "def f(d, seq, cand):\n"
               "    try:\n"
               "        return seq[0] or cand[0]\n"
               "    except Exception:\n"
               "        pass\n"
               "\n\ndef g(seq, cand):\n"
               "    return seq[0] or cand[0]\n")
        _git(self.root, "add", "tools/x/mod.py")
        rc, out = self._run_fast()
        self.assertEqual(rc, 1, out)
        self.assertIn("dead-fallback：1", out)
        self.assertIn("tools/x/mod.py:9", out)


class BaselineRawAndStdioAllLevelTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_baseline_rule_raw_returns_all_hits_for_added_line_filter(self):
        _write(self.root, "tools/x/mod.py",
               "def g(d):\n"
               "    try:\n"
               "        return d[\"b\"]\n"
               "    except KeyError:\n"
               "        pass\n"
               "\n\n"
               "def f(d):\n"
               "    try:\n"
               "        return d[\"a\"]\n"
               "    except ValueError:\n"
               "        pass\n")
        frozen = {"tools/x/mod.py": 1}
        old_style = T.check_except_pass(self.root, only={"tools/x/mod.py"}, frozen=frozen)["new"]
        raw = T.check_except_pass(self.root, only={"tools/x/mod.py"}, frozen=frozen, raw=True)["new"]
        self.assertEqual([h[1] for h in old_style], [11])
        self.assertEqual([h[1] for h in raw], [4, 11])

    def test_exit_in_library_only_uses_whole_tree_importers(self):
        _write(self.root, "tools/x/lib.py", "import sys\n\nsys.exit(2)\n")
        _write(self.root, "other.py", "import lib\n")
        hits = T.exit_in_library(self.root, only={"tools/x/lib.py"})
        self.assertEqual([(h[0], h[1]) for h in hits], [("tools/x/lib.py", 3)])

    def test_stdio_guard_accepts_subdir_only_paths(self):
        _write(self.root, "tools/x/run_tool.py",
               "if __name__ == \"__main__\":\n    print(\"✓ ok\")\n")
        self.assertEqual(toollint.check_stdio_guard(self.root, only=["tools/x/run_tool.py"]),
                         ["tools/x/run_tool.py"])


class StagedBaselineAndStdioTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        _git(self.root, "init", "-q")
        _write(self.root, "diagnostics/probes/bootstrap_assets.py",
               "def f(d):\n"
               "    try:\n"
               "        return d[\"a\"]\n"
               "    except ValueError:\n"
               "        pass\n")
        _git(self.root, "add", "-A")
        _git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")

    def tearDown(self):
        self.td.cleanup()

    def _run_fast(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = toollint.run_fast(self.root, self.root)
        return rc, buf.getvalue()

    def test_new_violation_above_legacy_baseline_entry_is_not_swallowed(self):
        _write(self.root, "diagnostics/probes/bootstrap_assets.py",
               "def g(d):\n"
               "    try:\n"
               "        return d[\"b\"]\n"
               "    except KeyError:\n"
               "        pass\n"
               "\n\n"
               "def f(d):\n"
               "    try:\n"
               "        return d[\"a\"]\n"
               "    except ValueError:\n"
               "        pass\n")
        _git(self.root, "add", "diagnostics/probes/bootstrap_assets.py")
        rc, out = self._run_fast()
        self.assertEqual(rc, 1, out)
        self.assertIn("except-pass：1", out)
        self.assertIn("diagnostics/probes/bootstrap_assets.py:4", out)
        self.assertNotIn("bootstrap_assets.py:11", out)

    def test_new_subdir_main_script_without_stdio_guard_blocks(self):
        _write(self.root, "tools/x/run_tool.py",
               "if __name__ == \"__main__\":\n    print(\"✓ ok\")\n")
        _git(self.root, "add", "tools/x/run_tool.py")
        rc, out = self._run_fast()
        self.assertEqual(rc, 1, out)
        self.assertIn("stdio-guard：1", out)
        self.assertIn("tools/x/run_tool.py", out)

    def test_new_subdir_guarded_main_script_passes(self):
        _write(self.root, "tools/x/run_tool.py",
               "if __name__ == \"__main__\":\n"
               "    from rigcheck_util import ensure_utf8_stdio\n"
               "    ensure_utf8_stdio()\n"
               "    print(\"✓ ok\")\n")
        _git(self.root, "add", "tools/x/run_tool.py")
        rc, out = self._run_fast()
        self.assertEqual(rc, 0, out)
        self.assertIn("stdio-guard：0", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)