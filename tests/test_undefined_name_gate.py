# -*- coding: utf-8 -*-
"""test_undefined_name_gate.py — undefined name 闸的覆盖与作用域回归（2026-12-20）。

背景（全仓脚本质量摸排）：旧 `check_unbound_names` 是文件级并集近似（别处同名局部变量
算已绑定，跨函数漏报），且 `--fast` 只看根级文件；修掉的 14 处真实 undefined name 全在
子目录（tools/ workflows/ diagnostics/ scripts/ tests/ archive/）且全被漏掉。

本文件钉住：
  1. flake8 F821 作用域判定能抓到跨函数泄漏的未定义名；
  2. `check_unbound_names(scope="all")` 递归并返回相对路径三元组；
  3. `_staged_undefined_hits` 只判新增行（老文件存量不连坐），新增行里的未定义名必抓；
  4. pre-commit 触发范围覆盖全部 .py（不再只限根级/声明层）。
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import toollint  # noqa: E402
from infrastructure.ci import precommit_paths  # noqa: E402


def _write(root: Path, rel: str, text: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


_GIT_LEAK = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY",
             "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_PREFIX", "GIT_COMMON_DIR",
             "GIT_CONFIG", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_COUNT",
             "GIT_NAMESPACE")


def _git(cwd: Path, *args):
    """在临时仓里跑 git：必须剔掉钩子环境漏进来的 GIT_*（否则会改到真实仓的 HEAD/config）。

    2026-12-20 实测：pre-commit 里跑测试时继承 GIT_DIR，临时仓的 `git commit init`
    写到了真实分支 HEAD、`git config` 写进共享 bare 仓 config。这里先清洗再执行。
    """
    env = {k: v for k, v in os.environ.items() if k not in _GIT_LEAK}
    return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], cwd=str(cwd),
                          check=True, capture_output=True, text=True, env=env)


class Flake8ScopeTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def test_cross_function_local_not_treated_as_bound(self):
        """旧 unbound_scan 把整文件并集当绑定：a() 里的局部 x 会掩盖 b() 里的未定义 x。"""
        _write(self.root, "tools/x/mod.py", "def a():\n    x = 1\n\n\ndef b():\n    return x\n")
        raw, why = toollint._flake8_f821(self.root, ["tools/x/mod.py"])
        self.assertEqual(why, "")
        self.assertEqual([(r[0], r[1], r[3]) for r in raw], [("tools/x/mod.py", 6, "x")])

    def test_check_unbound_names_all_scope_relative_three_tuple(self):
        _write(self.root, "tools/x/mod.py", "print(nope_name)\n")
        hits = toollint.check_unbound_names(self.root, scope="all")
        self.assertEqual(len(hits), 1)
        self.assertEqual(len(hits[0]), 3)
        self.assertEqual(hits[0][:2], ("tools/x/mod.py", 1))
        self.assertIn("nope_name", hits[0][2])

    def test_only_accepts_relative_path_and_skips_others(self):
        _write(self.root, "tools/x/mod.py", "print(nope_name)\n")
        self.assertEqual(toollint.check_unbound_names(self.root, scope="all", only={"nope.py"}), [])
        got = toollint.check_unbound_names(self.root, scope="all", only={"tools/x/mod.py"})
        self.assertEqual([h[0] for h in got], ["tools/x/mod.py"])

    def test_root_scope_does_not_see_subdir(self):
        _write(self.root, "tools/x/mod.py", "print(nope_name)\n")
        self.assertEqual(toollint.check_unbound_names(self.root), [])


class Flake8PartialResultTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rel = "tools/x/mod.py"
        self.path = _write(self.root, self.rel,
                           "def a():\n    precise_only = 1\n"
                           "def b():\n    return precise_only\n"
                           "print(fallback_only)\nprint(old_issue)\n")

    def scan(self, rc, stdout, stderr=""):
        return mock.patch.object(toollint, "run_capture",
                                 return_value=subprocess.CompletedProcess([], rc, stdout, stderr))

    def test_empty_failure_runs_legacy_scanner(self):
        for stderr in ("", "python launcher refused"):
            with self.subTest(stderr=stderr):
                with self.scan(1, "", stderr), contextlib.redirect_stderr(io.StringIO()) as note:
                    hits = toollint.check_unbound_names(self.root, scope="all")
                self.assertTrue(any("fallback_only" in row[2] for row in hits), hits)
                self.assertIn("F821", note.getvalue())
        with self.scan(1, "", "python launcher refused"):
            hits, why = toollint._staged_undefined_hits(self.root, [self.rel], {self.rel: {5}})
        self.assertTrue(why)
        self.assertEqual([h[:2] for h in hits], [(self.rel, 5)])

    def test_partial_results_keep_attributed_rows_and_only_read_requested_paths(self):
        outside = self.root.parent / "unrequested.py"
        good = f"{self.path}:4:12: F821 undefined name 'precise_only'\n"
        bad = f"{outside}:9:7: F821 undefined name 'unrelated'\n"
        duplicate = f"{self.rel}:5:7: F821 undefined name 'fallback_only'\n"
        malformed = "tools/x/mod.py:2:1: F821 undefined name 'bad_trailer' NOT A RECORD\n"
        with self.scan(2, good + bad + duplicate + malformed), \
                mock.patch.object(toollint, "_snippet_of", wraps=toollint._snippet_of) as snippet, \
                contextlib.redirect_stderr(io.StringIO()) as note:
            hits = toollint.check_unbound_names(self.root, scope="all")
        names = [h[2].split(" ", 1)[0] for h in hits]
        self.assertEqual(names, ["precise_only", "fallback_only", "old_issue"], hits)
        self.assertTrue(all(call.args[1] == self.rel for call in snippet.call_args_list))
        self.assertNotIn(str(outside), note.getvalue())
        with self.scan(1, good + bad + duplicate + malformed):
            staged, why = toollint._staged_undefined_hits(self.root, [self.rel],
                                                         {self.rel: {4, 5}})
        self.assertTrue(why)
        self.assertEqual([h[2].split(" ", 1)[0] for h in staged],
                         ["precise_only", "fallback_only"], staged)

    def test_complete_clean_and_absolute_known_rows(self):
        with self.scan(0, "", "benign SyntaxWarning"):
            self.assertEqual(toollint._flake8_f821(self.root, [self.rel]), ([], ""))
        line = f"{self.path}:4:12: F821 undefined name 'precise_only'\n"
        with self.scan(1, line, "benign SyntaxWarning"):
            self.assertEqual(toollint._flake8_f821(self.root, [self.rel]),
                             ([(self.rel, 4, 12, "precise_only")], ""))
        with self.scan(0, line):
            hits, why = toollint._flake8_f821(self.root, [self.rel])
            self.assertEqual(hits, [(self.rel, 4, 12, "precise_only")])
            self.assertTrue(why)



class StagedIncrementTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        _git(self.root, "init", "-q")

    def tearDown(self):
        self.td.cleanup()

    def test_staged_subdir_new_line_caught_but_legacy_line_not(self):
        # 第一版：子目录里已有一处存量未定义名（第 2 行）
        _write(self.root, "tools/x/mod.py", "def old():\n    return legacy_undef\n")
        _git(self.root, "add", "-A")
        _git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        # 第二版：只在文件末尾追加新函数（新增行 4-5），不动存量行
        _write(self.root, "tools/x/mod.py",
               "def old():\n    return legacy_undef\n\n\ndef fresh():\n    return brand_new_undef\n")
        _git(self.root, "add", "tools/x/mod.py")
        paths, added = toollint._diff_py_all(self.root)
        self.assertEqual(paths, ["tools/x/mod.py"])
        self.assertEqual(added["tools/x/mod.py"], {3, 4, 5, 6})
        hits, why = toollint._staged_undefined_hits(self.root, paths, added)
        self.assertEqual(why, "")
        names = [h[2].split("|", 1)[0].strip() for h in hits]
        self.assertEqual(names, ["brand_new_undef"], f"存量行不该连坐，实得 {hits}")

    def test_fast_gate_discloses_fallback_without_counting_old_lines(self):
        rel = "tools/x/mod.py"
        text = "def old():\n    return legacy_undef\n"
        _write(self.root, rel, text)
        _git(self.root, "add", "-A")
        _git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init")
        _write(self.root, rel, text + "\n\ndef fresh():\n    return brand_new_undef\n")
        _git(self.root, "add", rel)
        capture = toollint.run_capture

        def unavailable(argv, *args, **kwargs):
            if "flake8" in argv:
                return subprocess.CompletedProcess(argv, 1, "", "launcher refused")
            return capture(argv, *args, **kwargs)

        with mock.patch.object(toollint, "run_capture", side_effect=unavailable), \
                contextlib.redirect_stdout(io.StringIO()) as out, \
                contextlib.redirect_stderr(io.StringIO()) as err:
            rc = toollint.run_fast(self.root, self.root)
        self.assertEqual(rc, 1, out.getvalue())
        self.assertIn("brand_new_undef", out.getvalue())
        self.assertNotIn("legacy_undef", out.getvalue())
        self.assertIn("F821 降级", err.getvalue())

    def test_git_helper_ignores_inherited_git_dir(self):
        """钩子环境漏进来的 GIT_DIR/GIT_INDEX_FILE 不许把临时仓操作带到真实仓。"""
        with mock.patch.dict(os.environ, {"GIT_DIR": str(self.root / "no-such-gitdir"),
                                          "GIT_INDEX_FILE": str(self.root / "no-index")}):
            r = _git(self.root, "rev-parse", "--show-toplevel")
            self.assertEqual(Path(r.stdout.strip()).resolve(), self.root.resolve())

    def test_staged_clean_subdir_has_no_hits(self):
        _write(self.root, "tests/test_x.py", "x = 1\nprint(x)\n")
        _git(self.root, "add", "-A")
        paths, added = toollint._diff_py_all(self.root)
        self.assertEqual(paths, ["tests/test_x.py"])
        hits, why = toollint._staged_undefined_hits(self.root, paths, added)
        self.assertEqual((hits, why), ([], ""))


class PrecommitScopeTest(unittest.TestCase):
    def test_any_py_in_scope_except_init(self):
        self.assertTrue(precommit_paths._script_in_scope("/repo", "tools/x/mod.py"))
        self.assertTrue(precommit_paths._script_in_scope("/repo", "tests/test_x.py"))
        self.assertTrue(precommit_paths._script_in_scope("/repo", "run.py"))
        self.assertFalse(precommit_paths._script_in_scope("/repo", "tools/x/__init__.py"))
        self.assertFalse(precommit_paths._script_in_scope("/repo", "docs/a.md"))


if __name__ == "__main__":
    unittest.main(verbosity=2)