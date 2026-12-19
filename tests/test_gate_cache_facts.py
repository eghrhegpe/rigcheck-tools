# -*- coding: utf-8 -*-
"""`gate_cache.facts_*` 的契约：命中要真命中，失效要真失效。

这份缓存是「按文件事实」的通用层（2026-12-15），两个调用方都不便宜：
`toollint._script_refs` 读全仓 1070 个 .py（5s）、`check_thresholds.scan_all` 逐行套正则（5s）。
缓存键用 (相对路径, mtime_ns, size) —— 省掉的正是「读文件算 sha」那一步，
所以它的正确性完全押在「文件一改，键就变」上。三条边界：

  · 同签名 → 第二次不许再算（否则缓存没意义）；
  · **改内容 → 必须重算**（这是该缓存唯一的失守方向）；
  · 不同 tag 之间不许串味（toollint 与 thresholds 各自一套）。
"""
import os
import pathlib
import shutil
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from infrastructure.ci import gate_cache as GC  # noqa: E402


class FactsCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self._old = GC.CACHE_DIR
        GC.CACHE_DIR = self.tmp
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        self.f = self.tmp / "x.py"
        self.f.write_text("a = 1\n", encoding="utf-8")

    def tearDown(self):
        GC.CACHE_DIR = self._old
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _sig(self):
        st = self.f.stat()
        return (st.st_mtime_ns, st.st_size)

    def test_hit_and_flush(self):
        GC.facts_put("t", "x.py", self._sig(), {"v": 1})
        GC.facts_flush()
        self.assertTrue((self.tmp / "facts_t.json").is_file())
        GC._FACTS.clear()                      # 模拟换进程
        GC._FACTS_DIRTY.clear()
        self.assertEqual(GC.facts_get("t", "x.py", self._sig()), {"v": 1})

    def test_content_change_invalidates(self):
        GC.facts_put("t", "x.py", self._sig(), {"v": 1})
        old = self._sig()
        self.f.write_text("a = 2\nb = 3\n", encoding="utf-8")
        self.assertNotEqual(self._sig(), old)
        self.assertIsNone(GC.facts_get("t", "x.py", self._sig()))

    def test_tags_are_isolated(self):
        GC.facts_put("a", "x.py", self._sig(), 1)
        self.assertIsNone(GC.facts_get("b", "x.py", self._sig()))


if __name__ == "__main__":
    unittest.main(verbosity=2)