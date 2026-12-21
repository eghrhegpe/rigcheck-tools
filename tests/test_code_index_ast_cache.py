# -*- coding: utf-8 -*-
"""code_index AST 事实缓存的失效契约。

缓存只复用「相对路径 + 内容 sha1」相同的 AST 派生事实；任何内容变化（包括同大小 +
保留 mtime 的替换）、删除、重命名或语法错误都必须得到当次扫描的真实结果，不能返回旧判词。
"""
import ast
import json
import os
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from infrastructure.ci import gate_cache as GC  # noqa: E402
from infrastructure.registry import code_index  # noqa: E402


class CodeIndexAstCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.root = self.tmp / "repo"
        self.root.mkdir()
        self.src = self.root / "alpha.py"
        self.src.write_text("def alpha_one():\n    return 1\n", encoding="utf-8")
        self._old_cache = GC.CACHE_DIR
        GC.CACHE_DIR = self.tmp / "cache"
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()

    def tearDown(self):
        GC.CACHE_DIR = self._old_cache
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _scan(self):
        return code_index._scan_module_paths(sorted(self.root.glob("*.py")), cache_root=self.root)

    def test_warm_hit_skips_ast_parse(self):
        cold = self._scan()
        self.assertEqual([d["name"] for d in cold["alpha"]["defs"]], ["alpha_one"])
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        with mock.patch.object(code_index.ast, "parse", wraps=ast.parse) as parse:
            warm = self._scan()
        self.assertEqual(parse.call_count, 0)
        self.assertEqual(warm["alpha"]["imports"], cold["alpha"]["imports"])
        self.assertEqual(warm["alpha"]["defs"], cold["alpha"]["defs"])
        self.assertIn("alpha_one", warm["alpha"]["text"])

    def test_same_size_content_change_invalidates(self):
        self._scan()
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        self.src.write_text("def alpha_two():\n    return 1\n", encoding="utf-8")
        with mock.patch.object(code_index.ast, "parse", wraps=ast.parse) as parse:
            warm = self._scan()
        self.assertEqual(parse.call_count, 1)
        self.assertEqual([d["name"] for d in warm["alpha"]["defs"]], ["alpha_two"])

    def test_same_size_preserved_mtime_change_invalidates(self):
        self._scan()
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        st = self.src.stat()
        old = self.src.read_text(encoding="utf-8")
        new = old.replace("alpha_one", "alpha_two")
        self.assertEqual(len(old), len(new))
        self.src.write_text(new, encoding="utf-8")
        os.utime(self.src, ns=(st.st_atime_ns, st.st_mtime_ns))
        with mock.patch.object(code_index.ast, "parse", wraps=ast.parse) as parse:
            warm = self._scan()
        self.assertEqual(parse.call_count, 1)
        self.assertEqual([d["name"] for d in warm["alpha"]["defs"]], ["alpha_two"])

    def test_delete_and_rename_do_not_return_old_entry(self):
        self._scan()
        self.src.unlink()
        gone = self._scan()
        self.assertNotIn("alpha", gone)
        renamed = self.root / "beta.py"
        self.src.write_text("def alpha_one():\n    return 1\n", encoding="utf-8")
        self.src.rename(renamed)
        got = self._scan()
        self.assertNotIn("alpha", got)
        self.assertEqual([d["name"] for d in got["beta"]["defs"]], ["alpha_one"])

    def test_syntax_error_is_cached_as_error(self):
        bad = self.root / "bad.py"
        bad.write_text("def broken(:\n", encoding="utf-8")
        first = self._scan()
        self.assertTrue(any(e.startswith("bad.py:") for e in first["_parse_errors"]))
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        with mock.patch.object(code_index.ast, "parse", wraps=ast.parse) as parse:
            second = self._scan()
        self.assertEqual(parse.call_count, 0)
        self.assertTrue(any(e.startswith("bad.py:") for e in second["_parse_errors"]))

    def test_cache_payload_roundtrips_text(self):
        cold = self._scan()
        payload = json.loads((GC.CACHE_DIR / "facts_code_index_ast_v3.json").read_text(encoding="utf-8"))
        entry = payload["alpha.py"]["v"]
        self.assertEqual(entry["text"], cold["alpha"]["text"])
        self.assertIn("alpha_one", entry["text"])


if __name__ == "__main__":
    unittest.main(verbosity=2)