# -*- coding: utf-8 -*-
"""code_index 消费 RepoFactsSnapshot 的契约：快照命中不 parse，结果逐项一致，失效回退旧扫描。"""
import os
import pathlib
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from infrastructure.ci import gate_cache as GC  # noqa: E402
from infrastructure.ci import repo_facts as RF  # noqa: E402
from infrastructure.registry import code_index  # noqa: E402


class CodeIndexSnapshotConsumerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.root = self.tmp / "repo"
        self.root.mkdir()
        (self.root / "alpha.py").write_text(
            '"""Alpha 模块。"""\nimport beta\nfrom core.verdict import emit_rc\n\n'
            "def alpha_one():\n    return beta.VALUE\n", encoding="utf-8")
        (self.root / "beta.py").write_text('"""Beta。"""\nVALUE = 1\n\ndef beta_one():\n    return VALUE\n', encoding="utf-8")
        (self.root / "other.py").write_text("# mentions alpha\nX = 1\n", encoding="utf-8")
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

    def _env(self, snap, snap_id=None):
        p = RF.save_snapshot(snap, self.tmp / "facts.json")
        return {RF.SNAPSHOT_ENV: str(p),
                RF.SNAPSHOT_ID_ENV: snap["snapshot_id"] if snap_id is None else snap_id}

    def _fallback(self):
        files = code_index._module_paths(self.root, False)
        return code_index._scan_module_paths(files, cache_root=None)

    def test_snapshot_consumer_matches_fallback_without_ast_parse(self):
        snap = RF.build_snapshot(self.root)
        fallback = self._fallback()
        with mock.patch.dict(os.environ, self._env(snap), clear=False), \
                mock.patch.object(code_index.ast, "parse", side_effect=AssertionError("不应重复 parse")):
            mods = code_index.scan_modules(self.root)
        self.assertEqual(sorted(k for k in mods if k != "_parse_errors"),
                         sorted(k for k in fallback if k != "_parse_errors"))
        for key in ("alpha", "beta", "other"):
            self.assertEqual(mods[key]["doc"], fallback[key]["doc"])
            self.assertEqual(mods[key]["imports"], fallback[key]["imports"])
            self.assertEqual(mods[key]["defs"], fallback[key]["defs"])
        self.assertEqual(mods["_parse_errors"], fallback["_parse_errors"])
        self.assertNotIn("text", mods["alpha"])

    def test_references_reads_text_lazily_in_snapshot_mode(self):
        snap = RF.build_snapshot(self.root)
        with mock.patch.dict(os.environ, self._env(snap), clear=False):
            mods = code_index.scan_modules(self.root)
        info = code_index.references("alpha", mods, root=self.root)
        self.assertTrue(info["found"])
        self.assertIn("other", [f for f, _ in info["mentions"]])

    def test_invalid_or_stale_snapshot_falls_back_to_original_scan(self):
        snap = RF.build_snapshot(self.root)
        env = self._env(snap, snap_id="wrong-snapshot-id")
        with mock.patch.dict(os.environ, env, clear=False), \
                mock.patch.object(code_index.ast, "parse", wraps=code_index.ast.parse) as parse:
            mods = code_index.scan_modules(self.root)
        self.assertGreaterEqual(parse.call_count, 3)
        self.assertIn("alpha_one", [d["name"] for d in mods["alpha"]["defs"]])

    def test_missing_file_fact_in_snapshot_falls_back(self):
        snap = RF.build_snapshot(self.root)
        snap["ast"].pop("beta.py")
        snap["snapshot_id"] = RF._snapshot_id(snap)
        with mock.patch.dict(os.environ, self._env(snap), clear=False), \
                mock.patch.object(code_index.ast, "parse", wraps=code_index.ast.parse) as parse:
            mods = code_index.scan_modules(self.root)
        self.assertGreaterEqual(parse.call_count, 3)
        self.assertIn("beta_one", [d["name"] for d in mods["beta"]["defs"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)