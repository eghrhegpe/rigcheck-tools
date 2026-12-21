# -*- coding: utf-8 -*-
"""RepoFactsSnapshot 契约：一次采集、多 Worker 只读、内容签名可验证。

覆盖：
  · 仓库身份 / 文件清单 / AST / 测试清单 / 反向依赖图 / 解析错误
  · 快照内容 id、落盘回读、篡改检测
  · 同大小 + 恢复 mtime 的内容替换也必须失效（不能只看 (mtime_ns, size)）
  · Worker 只读 RIGCHECK_REPO_FACTS，不重新构建快照
"""
import ast
import json
import os
import pathlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
T_OS_ENV = dict(os.environ)
sys.path.insert(0, str(ROOT))

from infrastructure.ci import gate_cache as GC  # noqa: E402
from infrastructure.ci import repo_facts as RF  # noqa: E402


class RepoFactsSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.root = self.tmp / "repo"
        (self.root / "core").mkdir(parents=True)
        (self.root / "tests").mkdir()
        (self.root / "core" / "__init__.py").write_text("", encoding="utf-8")
        (self.root / "core" / "b.py").write_text("VALUE = 1\n", encoding="utf-8")
        (self.root / "core" / "a.py").write_text(
            "from .b import VALUE\n\ndef alpha_one():\n    return VALUE\n", encoding="utf-8")
        (self.root / "tests" / "test_a.py").write_text(
            "import unittest\nimport core.a\n\n"
            "class AlphaTest(unittest.TestCase):\n    def test_x(self):\n        pass\n\n"
            "def test_top():\n    pass\n\n"
            "if __name__ == '__main__':\n    unittest.main()\n", encoding="utf-8")
        (self.root / "tests" / "test_script.py").write_text(
            "import bpy\n\ndef main():\n    assert True\n\nmain()\n", encoding="utf-8")
        (self.root / "broken.py").write_text("def broken(:\n", encoding="utf-8")
        (self.root / "notes.txt").write_text("hello\n", encoding="utf-8")
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@e",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@e"}
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "."], cwd=self.root, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=self.root, check=True, env=env)
        self._old_cache = GC.CACHE_DIR
        GC.CACHE_DIR = self.tmp / "cache"
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        if hasattr(GC, "_FACTS_DIRTY_KEYS"):
            GC._FACTS_DIRTY_KEYS.clear()

    def tearDown(self):
        GC.CACHE_DIR = self._old_cache
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        if hasattr(GC, "_FACTS_DIRTY_KEYS"):
            GC._FACTS_DIRTY_KEYS.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_snapshot_contains_all_fact_families(self):
        snap = RF.build_snapshot(self.root)
        self.assertEqual(snap["schema"], RF.SCHEMA)
        self.assertEqual(len(snap["identity"]["head"]), 40)
        self.assertFalse(snap["identity"]["dirty"])
        paths = {f["path"] for f in snap["inventory"]["files"]}
        self.assertIn("core/a.py", paths)
        self.assertIn("notes.txt", paths)
        self.assertIn("tests/test_a.py", paths)
        ast_facts = snap["ast"]["core/a.py"]
        self.assertIn("core.b", ast_facts["module_imports"])
        self.assertIn("alpha_one", [d["name"] for d in ast_facts["defs"]])
        self.assertEqual(snap["graph"]["forward"]["core/a.py"], ["core/b.py"])
        self.assertIn("core/a.py", snap["graph"]["reverse"]["core/b.py"])
        self.assertIn("tests/test_a.py", snap["graph"]["reverse"]["core/a.py"])
        tinfo = snap["tests"]["tests/test_a.py"]
        self.assertEqual(tinfo["classes"][0]["name"], "AlphaTest")
        self.assertIn("test_x", tinfo["classes"][0]["methods"])
        self.assertIn("test_top", tinfo["functions"])
        self.assertTrue(tinfo["has_main"])
        self.assertTrue(snap["tests"]["tests/test_script.py"]["requires_blender"])
        self.assertIn("broken.py", snap["parse_errors"])
        self.assertIn("tests/test_a.py", snap["resource_profile"])

    def test_roundtrip_snapshot_id_and_tamper_detection(self):
        snap = RF.build_snapshot(self.root)
        p = self.tmp / "snap.json"
        RF.save_snapshot(snap, p)
        loaded = RF.load_snapshot(p)
        self.assertEqual(loaded["snapshot_id"], snap["snapshot_id"])
        self.assertEqual(loaded["graph"], snap["graph"])
        self.assertTrue(RF.verify_snapshot(loaded, self.root)[0])
        bad = json.loads(p.read_text(encoding="utf-8"))
        bad["identity"]["head"] = "0" * 40
        ok, reasons = RF.verify_snapshot(bad, self.root)
        self.assertFalse(ok)
        self.assertTrue(any("snapshot_id" in r or "head" in r for r in reasons))

    def test_same_size_preserved_mtime_edit_and_rename_invalidate(self):
        snap = RF.build_snapshot(self.root)
        b = self.root / "core" / "b.py"
        st = b.stat()
        b.write_text("VALUE = 2\n", encoding="utf-8")
        os.utime(b, ns=(st.st_atime_ns, st.st_mtime_ns))
        self.assertEqual(b.stat().st_size, st.st_size)
        ok, reasons = RF.verify_snapshot(snap, self.root)
        self.assertFalse(ok)
        self.assertTrue(any("core/b.py" in r for r in reasons))
        RF.build_snapshot(self.root)
        a = self.root / "core" / "a.py"
        a.rename(self.root / "core" / "renamed.py")
        ok2, reasons2 = RF.verify_snapshot(snap, self.root)
        self.assertFalse(ok2)
        self.assertTrue(any("core/a.py" in r or "renamed.py" in r for r in reasons2))

    def test_impacted_tests_static_closure_and_conservative_fallback(self):
        snap = RF.build_snapshot(self.root)
        hit = RF.impacted_tests(snap, ["core/b.py"])
        self.assertFalse(hit["all_tests"])
        self.assertIn("tests/test_a.py", hit["affected_tests"])
        self.assertIn("core/a.py", hit["affected_modules"])
        self.assertEqual(hit["coverage_confidence"], "static-closure")
        test_change = RF.impacted_tests(snap, ["tests/test_a.py"])
        self.assertIn("tests/test_a.py", test_change["affected_tests"])
        unknown = RF.impacted_tests(snap, ["notes.txt"])
        self.assertTrue(unknown["all_tests"])
        self.assertEqual(set(unknown["affected_tests"]), set(snap["tests"]))
        self.assertTrue(unknown["reasons"])
        infra = RF.impacted_tests(snap, ["infrastructure/ci/testrun.py"])
        self.assertTrue(infra["all_tests"])
        orphan = self.tmp / "repo" / "core" / "orphan.py"
        orphan.write_text("X = 1\n", encoding="utf-8")
        snap2 = RF.build_snapshot(self.root)
        fallback = RF.impacted_tests(snap2, ["core/orphan.py"])
        self.assertTrue(fallback["all_tests"])
        self.assertIn("保守回退全量", " ".join(fallback["reasons"]))

    def test_worker_reads_env_snapshot_without_building(self):
        snap = RF.build_snapshot(self.root)
        p = self.tmp / "worker.json"
        RF.save_snapshot(snap, p)
        with mock.patch.object(RF, "build_snapshot", side_effect=AssertionError("worker 不得重建快照")):
            # testrun 父进程会同时注入真实仓库的 SNAPSHOT_ID_ENV，这里必须换成夹具自己的 id，
            # 否则 id 校验必然把它当作旧快照拒掉（本地裸跑无该变量，掩盖了此依赖）。
            with mock.patch.dict(os.environ, {RF.SNAPSHOT_ENV: str(p),
                                             RF.SNAPSHOT_ID_ENV: snap["snapshot_id"]}):
                got = RF.snapshot_from_env()
        self.assertEqual(got["snapshot_id"], snap["snapshot_id"])

    def test_testrun_parent_publishes_snapshot_to_worker_env(self):
        from infrastructure.ci import testrun as T
        old_env = dict(T._CHILD_ENV)
        try:
            meta = T._prepare_repo_facts(self.root)
            self.assertIn(RF.SNAPSHOT_ENV, T._CHILD_ENV)
            worker = RF.snapshot_from_env(T._CHILD_ENV)
            self.assertIsNotNone(worker)
            self.assertEqual(worker["snapshot_id"], meta["snapshot_id"])
            self.assertIn("tests/test_a.py", worker["tests"])
        finally:
            T._CHILD_ENV.clear()
            T._CHILD_ENV.update(old_env)
            Path(meta["path"]).unlink(missing_ok=True)

    def test_ast_cache_invalidates_preserved_mtime_same_size_edit(self):
        RF.build_snapshot(self.root)
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        a = self.root / "core" / "a.py"
        st = a.stat()
        old = a.read_text(encoding="utf-8")
        new = old.replace("alpha_one", "alpha_two")
        self.assertEqual(len(old), len(new))
        a.write_text(new, encoding="utf-8")
        os.utime(a, ns=(st.st_atime_ns, st.st_mtime_ns))
        with mock.patch.object(RF.ast, "parse", wraps=ast.parse) as parse:
            snap = RF.build_snapshot(self.root)
        self.assertGreaterEqual(parse.call_count, 1)
        names = [d["name"] for d in snap["ast"]["core/a.py"]["defs"]]
        self.assertIn("alpha_two", names)
        self.assertNotIn("alpha_one", names)

    def test_build_retries_once_when_file_changes_during_snapshot(self):
        a = self.root / "core" / "a.py"
        orig = RF._parse_python
        calls = {"n": 0}

        def flaky(src, rel):
            if rel == "core/a.py" and calls["n"] == 0:
                calls["n"] += 1
                a.write_text("from .b import VALUE\n\ndef alpha_one():\n    return VALUE\n\n"
                             "def beta_new():\n    return 2\n", encoding="utf-8")
            return orig(src, rel)
        with mock.patch.object(RF, "_parse_python", side_effect=flaky):
            snap = RF.build_snapshot(self.root)
        self.assertIn("beta_new", [d["name"] for d in snap["ast"]["core/a.py"]["defs"]])
        self.assertGreaterEqual(calls["n"], 1)

    def test_build_fails_if_repo_keeps_changing(self):
        a = self.root / "core" / "a.py"
        orig = RF._parse_python
        count = {"n": 0}

        def always_move(src, rel):
            if rel == "core/a.py":
                count["n"] += 1
                a.write_text("from .b import VALUE\n\ndef alpha_%d():\n    return 1\n" % count["n"],
                             encoding="utf-8")
            return orig(src, rel)
        with mock.patch.object(RF, "_parse_python", side_effect=always_move):
            with self.assertRaises(RF.SnapshotUnstableError):
                RF.build_snapshot(self.root, max_attempts=2)
        self.assertGreaterEqual(count["n"], 2)

    def test_tampered_snapshot_is_rejected_by_loader_and_worker(self):
        p = self.tmp / "bad.json"
        RF.save_snapshot(RF.build_snapshot(self.root), p)
        bad = json.loads(p.read_text(encoding="utf-8"))
        bad["identity"]["branch"] = "hijacked"
        p.write_text(json.dumps(bad), encoding="utf-8")
        with self.assertRaises(ValueError):
            RF.load_snapshot(p)
        with mock.patch.dict(os.environ, {RF.SNAPSHOT_ENV: str(p)}, clear=False):
            self.assertIsNone(RF.snapshot_from_env())
        good = RF.build_snapshot(self.root)
        RF.save_snapshot(good, p)
        with mock.patch.dict(os.environ, {RF.SNAPSHOT_ENV: str(p),
                                          RF.SNAPSHOT_ID_ENV: "wrong-id"}, clear=False):
            self.assertIsNone(RF.snapshot_from_env())

    def test_verify_snapshot_detects_branch_change(self):
        snap = RF.build_snapshot(self.root)
        subprocess.run(["git", "checkout", "-q", "-b", "other-branch"], cwd=self.root, check=True)
        ok, reasons = RF.verify_snapshot(snap, self.root)
        self.assertFalse(ok)
        self.assertTrue(any("branch" in r for r in reasons))

    def test_test_discovery_can_consume_snapshot(self):
        from core import ci_regression
        snap = RF.build_snapshot(self.root)
        old_env = dict(T_OS_ENV)
        try:
            T_OS_ENV[RF.SNAPSHOT_ENV] = str(RF.save_snapshot(snap, self.tmp / "disc.json"))
            T_OS_ENV[RF.SNAPSHOT_ID_ENV] = snap["snapshot_id"]
            with mock.patch.dict(os.environ, T_OS_ENV, clear=True):
                got = ci_regression.discover(self.root)
        finally:
            os.environ.clear()
            os.environ.update(old_env)
        self.assertEqual(got, ["tests/test_a.py", "tests/test_script.py"])
        self.assertEqual(got, ci_regression.discover(self.root))

    def test_warm_snapshot_hits_ast_cache_without_parse(self):
        RF.build_snapshot(self.root)
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        with mock.patch.object(RF.ast, "parse", wraps=ast.parse) as parse:
            snap = RF.build_snapshot(self.root)
        self.assertEqual(parse.call_count, 0)
        self.assertIn("alpha_one", [d["name"] for d in snap["ast"]["core/a.py"]["defs"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)