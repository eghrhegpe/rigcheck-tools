# -*- coding: utf-8 -*-
"""语义规则扫描面单源（2026-12-19）。

背景：族/分层目录化后 2093/2103 个 .py 在子目录；旧规则各自 `here.glob("*.py")` 只看根级
（10 件），pre-commit `_diff_py` 还用 `"/" not in p` 把子目录改动全部跳过。
这里钉住：安全语义规则必须与 `_canonical_py` 同源，子目录新违规能被发现。
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import toollint  # noqa: E402
from infrastructure.lint import toollint_rules as tr  # noqa: E402


class ScopeTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = Path(self._td.name)
        os.environ.pop("TOOLLINT_SCOPE", None)

    def tearDown(self):
        os.environ.pop("TOOLLINT_SCOPE", None)
        self._td.cleanup()

    def test_nested_family_and_layer_are_in_canonical_scope(self):
        (self.d / "run.py").write_text("# entry\n", encoding="utf-8")
        fam = self.d / "anim"; fam.mkdir()
        (fam / "anim_x.py").write_text("print(undefined_nested_name)\n", encoding="utf-8")
        (self.d / "architecture.json").write_text(
            '{"layers":{"tools":{"scripts":true}}}', encoding="utf-8")
        lay = self.d / "tools" / "gate"; lay.mkdir(parents=True)
        (lay / "gate_y.py").write_text("print(undefined_layer_name)\n", encoding="utf-8")
        names = {p.name for p in toollint._canonical_py(self.d)}
        self.assertTrue({"anim_x.py", "gate_y.py", "run.py"} <= names, names)
        hits = toollint.check_unbound_names(self.d)
        got = {h[0] for h in hits}
        self.assertIn("anim/anim_x.py", got)
        self.assertIn("tools/gate/gate_y.py", got)
        self.assertEqual(toollint.check_unbound_names(self.d, scope="root"), [])

    def test_nested_stdio_and_def_drift_are_seen(self):
        fam = self.d / "anim"; fam.mkdir()
        (fam / "anim_print.py").write_text(
            'if __name__ == "__main__":\n    print("✓ ok")\n', encoding="utf-8")
        (fam / "anim_dup.py").write_text(
            'def f(a):\n    return a\n\ndef f(a, b):\n    return b\n', encoding="utf-8")
        self.assertIn("anim/anim_print.py", toollint.check_stdio_guard(self.d))
        drift, _ = toollint.check_def_drift(self.d)
        self.assertTrue(any(h["file"].endswith("anim_dup.py") for h in drift), drift)

    def test_scan_with_only_resolves_subdir_file(self):
        fam = self.d / "anim"; fam.mkdir()
        (fam / "anim_x.py").write_text(
            "def g(d, k, x):\n    return d.get(k, {}).get(x)\n", encoding="utf-8")
        hits = tr.check_dead_fallback(self.d, only=["anim/anim_x.py"])
        self.assertTrue(hits, "pre-commit 传相对路径时必须能在子目录找到被改文件")

    def test_rule_scan_default_covers_nested_family(self):
        # 2026-12-20：_scan 默认口径 = registry.script_paths，不再默认 root。
        fam = self.d / "anim"; fam.mkdir()
        (fam / "anim_x.py").write_text(
            "def g(d):\n    return d.get('k', {}).get('x')\n", encoding="utf-8")
        hits = tr.check_dead_fallback(self.d)
        self.assertEqual([h[0] for h in hits], ["anim/anim_x.py"], hits)
        os.environ["TOOLLINT_SCOPE"] = "root"
        try:
            self.assertEqual(tr.check_dead_fallback(self.d), [])
        finally:
            os.environ.pop("TOOLLINT_SCOPE", None)

    def test_entry_convention_covers_nested_family(self):
        (self.d / "run.py").write_text("# entry\n", encoding="utf-8")
        fam = self.d / "anim"; fam.mkdir()
        (fam / "anim_bad.py").write_text(
            "import sys\ndef main():\n    return int(sys.argv[1])\n", encoding="utf-8")
        hits = toollint.check_entry_convention(self.d)
        self.assertIn("anim/anim_bad.py", hits, hits)

    def test_family_health_covers_layered_tree(self):
        fam = self.d / "anim"; fam.mkdir()
        (fam / "anim_ok.py").write_text('"""ok."""\n', encoding="utf-8")
        (self.d / "architecture.json").write_text(
            '{"layers":{"tools":{"scripts":true}}}', encoding="utf-8")
        lay = self.d / "tools" / "gate"; lay.mkdir(parents=True)
        (lay / "gate_bad.py").write_text('"""bad."""\nprint(undefined_layer_marker)\n', encoding="utf-8")
        res = toollint.check_family_health(self.d)
        self.assertGreaterEqual(res["checked"], 2, res)
        self.assertTrue(any("gate_bad.py" in x for x in res["f821"]), res)

    def test_diff_py_keeps_subdir_changes(self):
        d = self.d
        (d / "run.py").write_text("# entry\n", encoding="utf-8")
        fam = d / "anim"; fam.mkdir()
        (fam / "anim_x.py").write_text("x = 1\n", encoding="utf-8")
        git = ["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgsign=false"]
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", "init"], check=True)
        (fam / "anim_y.py").write_text("y = 2\n", encoding="utf-8")
        subprocess.run(git + ["add", "anim/anim_y.py"], check=True)
        files, newf, added = toollint._diff_py(d)
        self.assertIn("anim/anim_y.py", files, files)
        self.assertIn("anim/anim_y.py", newf, newf)
        self.assertIn(1, added["anim/anim_y.py"])

    def test_diff_py_sees_renamed_file_changes_only(self):
        # 2026-12-20：git mv + 追加一行；R 状态必须进 files，但不能把整份旧内容算成新增行。
        d = self.d
        git = ["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgsign=false"]
        subprocess.run(git + ["init", "-q"], check=True)
        fam = d / "anim"; fam.mkdir()
        (fam / "anim_old.py").write_text("".join(f"v{i}=1\n" for i in range(1, 11)), encoding="utf-8")
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", "init"], check=True)
        subprocess.run(git + ["mv", "anim/anim_old.py", "anim/anim_new.py"], check=True)
        with open(fam / "anim_new.py", "a", encoding="utf-8") as f:
            f.write("v11=1\n")
        subprocess.run(git + ["add", "anim/anim_new.py"], check=True)
        files, newf, added = toollint._diff_py(d)
        self.assertIn("anim/anim_new.py", files, files)
        self.assertNotIn("anim/anim_new.py", newf, newf)
        self.assertEqual(added["anim/anim_new.py"], {11}, added)

    def test_testrun_staged_selects_changed_tests_and_renames(self):
        from infrastructure.ci import testrun
        d = self.d
        git = ["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgsign=false"]
        subprocess.run(git + ["init", "-q"], check=True)
        (d / "anim").mkdir(); (d / "tests").mkdir()
        (d / "anim" / "anim_x.py").write_text("x = 1\n", encoding="utf-8")
        (d / "tests" / "test_anim_x.py").write_text("assert True\n", encoding="utf-8")
        (d / "tests" / "test_direct.py").write_text("assert True\n", encoding="utf-8")
        (d / "tests" / "test_extra.py").write_text("assert True\n", encoding="utf-8")
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", "init"], check=True)
        # 1) 改族目录脚本 + 直接改测试文件 + 重命名测试文件
        (d / "anim" / "anim_x.py").write_text("x = 2\n", encoding="utf-8")
        (d / "tests" / "test_direct.py").write_text("assert 1 == 1\n", encoding="utf-8")
        subprocess.run(git + ["mv", "tests/test_extra.py", "tests/test_moved.py"], check=True)
        subprocess.run(git + ["add", "-A"], check=True)
        old_root = testrun.ROOT
        testrun.ROOT = d
        try:
            got = {p.name for p in testrun.staged_tests()}
        finally:
            testrun.ROOT = old_root
        self.assertIn("test_anim_x.py", got)
        self.assertIn("test_direct.py", got)
        self.assertIn("test_moved.py", got)

    def test_precommit_script_scope_covers_family_and_tests(self):
        from infrastructure.ci import precommit_paths as P
        (self.d / "anim").mkdir()
        (self.d / "anim" / "anim_x.py").write_text("x=1\n", encoding="utf-8")
        (self.d / "tests").mkdir()
        (self.d / "tests" / "test_x.py").write_text("x=1\n", encoding="utf-8")
        self.assertTrue(P._script_in_scope(str(self.d), "anim/anim_x.py"))
        self.assertTrue(P._script_in_scope(str(self.d), "tests/test_x.py"))
        self.assertTrue(P._script_in_scope(str(self.d), "sub/x.py"))
        self.assertFalse(P._script_in_scope(str(self.d), "__init__.py"))
        # 族目录与未登记目录都必须运行增量闸；非 Python 跳过。
        (self.d / "toollint.py").write_text(
            "import sys\nprint('FAKE_FAIL')\nsys.exit(1)\n", encoding="utf-8")
        ok, msg = P.toollint_gate(str(self.d), ["anim/anim_x.py"])
        self.assertTrue(ok); self.assertIn("FAKE_FAIL", msg)
        ok, msg = P.toollint_gate(str(self.d), ["sub/x.py"])
        self.assertTrue(ok); self.assertIn("FAKE_FAIL", msg)
        self.assertEqual(P.toollint_gate(str(self.d), ["sub/x.md"]), (False, ""))

    def test_run_fast_catches_nested_new_violation(self):
        # 2026-12-20：_diff_py 返回相对路径后，run_fast 的 _new_hits 必须真能命中族目录新违规。
        import io
        from contextlib import redirect_stdout
        d = self.d
        git = ["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgsign=false"]
        subprocess.run(git + ["init", "-q"], check=True)
        fam = d / "anim"; fam.mkdir()
        (fam / "anim_ok.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", "init"], check=True)
        (fam / "anim_bad.py").write_text(
            "def g(d):\n    return d.get('k', {}).get('x')\n", encoding="utf-8")
        subprocess.run(git + ["add", "anim/anim_bad.py"], check=True)
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = toollint.run_fast(d.parent, d)
        out = buf.getvalue()
        self.assertEqual(rc, 1, out)
        self.assertIn("anim/anim_bad.py", out)

    def test_run_fast_catches_undefined_name_added_during_rename(self):
        import io
        from contextlib import redirect_stdout

        d = self.d
        git = ["git", "-C", str(d), "-c", "user.name=t", "-c", "user.email=t@e", "-c", "commit.gpgsign=false"]
        subprocess.run(git + ["init", "-q"], check=True)
        fam = d / "anim"; fam.mkdir()
        src = "print(old_undefined)\n" + "".join(f"v{i}=1\n" for i in range(20))
        (fam / "anim_old.py").write_text(src, encoding="utf-8")
        subprocess.run(git + ["add", "."], check=True)
        subprocess.run(git + ["commit", "-qm", "init"], check=True)
        subprocess.run(git + ["mv", "anim/anim_old.py", "anim/anim_new.py"], check=True)
        (fam / "anim_new.py").write_text(src + "print(new_undefined)\n", encoding="utf-8")
        subprocess.run(git + ["add", "anim/anim_new.py"], check=True)
        status = subprocess.check_output(git + ["diff", "--cached", "-M", "--name-status"], text=True)
        self.assertRegex(status, r"^R[0-9]+\t")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = toollint.run_fast(d.parent, d)
        out = buf.getvalue()
        self.assertEqual(rc, 1, out)
        self.assertIn("new_undefined", out)
        self.assertNotIn("old_undefined", out)

    def test_full_tier_uses_run_not_orphan_failure(self):
        with mock.patch.object(toollint, "run", return_value=0) as m:
            rc = toollint.run_tier(self.d, self.d, tier="full")
        self.assertEqual(rc, 0)
        self.assertTrue(m.called, "--tier full 必须真的执行全量 run()")

    def test_baseline_declarations_do_not_fake_references(self):
        (self.d / "run.py").write_text("# entry\n", encoding="utf-8")
        (self.d / "infrastructure" / "lint").mkdir(parents=True)
        (self.d / "infrastructure" / "lint" / "name_lint_baseline.py").write_text(
            'FROZEN = {"real.py": {"ghost_tool.py": 1}}\n', encoding="utf-8")
        (self.d / "ghost_tool.py").write_text("# orphan\n", encoding="utf-8")
        refs = toollint._script_refs(self.d)
        self.assertNotIn("name_lint_baseline", refs)
        self.assertFalse(any("ghost_tool" in ms for ms in refs.values()), refs)

    def test_mentions_of_multiline_import_with_comment(self):
        # 2026-12-19 实测：`from anim.x import (  # noqa\n...)` 括号后注释让旧正则漏掉模块名，
        # 导致 anim_defect_protocol 被 scripts-increment 误报「新增未收编」。
        f = self.d / "anim_sw.py"
        f.write_text("from anim.anim_defect_protocol import (  # noqa: E402\n    A, B)\n",
                     encoding="utf-8")
        class FakeCache:
            def facts_get(self, *a, **k):
                return None
            def facts_put(self, *a, **k):
                pass
        got = toollint._mentions_of(f, FakeCache())
        self.assertIn("anim_defect_protocol", got, got)

    def test_blender_wrapper_follows_local_import(self):
        # 薄壳入口本身不 import bpy，但委托的族内模块碰 bpy；声明 blender_script 不算分叉。
        fam = self.d / "anim"; fam.mkdir()
        core = fam / "anim_core.py"
        core.write_text("import bpy\n", encoding="utf-8")
        wrap = fam / "anim_wrap.py"
        wrap.write_text("from anim_core import run\n", encoding="utf-8")
        self.assertFalse(toollint._imports_bpy(wrap))
        self.assertTrue(toollint._bpy_via_local_import(wrap, self.d))

    def test_scan_stats_reports_canonical(self):
        (self.d / "run.py").write_text("#\n", encoding="utf-8")
        fam = self.d / "anim"; fam.mkdir()
        (fam / "anim_x.py").write_text("#\n", encoding="utf-8")
        st = toollint.scan_stats(self.d)
        self.assertEqual(st["root"], 1, st)
        self.assertEqual(st["canonical"], 2, st)


if __name__ == "__main__":
    unittest.main(verbosity=2)
