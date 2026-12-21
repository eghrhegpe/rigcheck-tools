# -*- coding: utf-8 -*-
"""facts_* 并发落盘契约：原子替换防的是半文件，合并 + 锁防的是丢更新。"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from infrastructure.ci import gate_cache as GC  # noqa: E402


WORKER = r'''
import os, pathlib, sys, time
sys.path.insert(0, sys.argv[1])
from infrastructure.ci import gate_cache as GC
GC.CACHE_DIR = pathlib.Path(sys.argv[2])
GC._FACTS.clear(); GC._FACTS_DIRTY.clear()
if hasattr(GC, "_FACTS_DIRTY_KEYS"): GC._FACTS_DIRTY_KEYS.clear()
tag, key, value, ready, go, done = sys.argv[3:9]
GC.facts_load(tag)
pathlib.Path(ready).write_text("1")
while not os.path.exists(go):
    time.sleep(0.01)
GC.facts_put(tag, key, (1, 2), {"v": value})
if key == "y.py":
    other = pathlib.Path(done).with_name("done_x.py")
    while not other.exists():
        time.sleep(0.01)
GC.facts_flush()
pathlib.Path(done).write_text("1")
'''


class FactsConcurrentFlushTest(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.cache = self.tmp / "cache"
        self.cache.mkdir()
        self.script = self.tmp / "worker.py"
        self.script.write_text(WORKER, encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _spawn(self, key, value):
        ready = self.tmp / f"ready_{key}"
        go = self.tmp / "go"
        done = self.tmp / f"done_{key}"
        p = subprocess.Popen([sys.executable, str(self.script), str(ROOT), str(self.cache),
                              "t", key, value, str(ready), str(go), str(done)])
        return p, ready, done

    def test_two_processes_flush_do_not_lose_each_other(self):
        p1 = self._spawn("a.py", "A")
        p2 = self._spawn("b.py", "B")
        deadline = 10
        for _, ready, _ in (p1, p2):
            while not ready.exists() and deadline > 0:
                import time
                time.sleep(0.02)
                deadline -= 0.02
        (self.tmp / "go").write_text("1")
        for p, _, done in (p1, p2):
            p.wait(timeout=10)
            self.assertEqual(p.returncode, 0)
            self.assertTrue(done.exists())
        GC.CACHE_DIR = self.cache
        GC._FACTS.clear()
        self.assertEqual(GC.facts_get("t", "a.py", (1, 2)), {"v": "A"})
        self.assertEqual(GC.facts_get("t", "b.py", (1, 2)), {"v": "B"})

    def test_late_writer_does_not_overwrite_other_process_key(self):
        # 预置 x=0；A/B 同时读到旧表。B 先改 x=1 落盘；A 随后只写 y=2，不能把 x 覆盖回 0。
        GC.CACHE_DIR = self.cache
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        GC.facts_put("t", "x.py", (1, 2), {"v": "0"})
        GC.facts_flush()
        GC._FACTS.clear()
        GC._FACTS_DIRTY.clear()
        p1 = self._spawn("y.py", "Y")
        p2 = self._spawn("x.py", "1")
        import time
        for _, ready, _ in (p1, p2):
            while not ready.exists():
                time.sleep(0.02)
        # 只放行 B（x.py）先跑完
        (self.tmp / "go").write_text("1")
        p2[0].wait(timeout=10)
        self.assertEqual(p2[0].returncode, 0)
        p1[0].wait(timeout=10)
        self.assertEqual(p1[0].returncode, 0)
        GC._FACTS.clear()
        self.assertEqual(GC.facts_get("t", "x.py", (1, 2)), {"v": "1"})
        self.assertEqual(GC.facts_get("t", "y.py", (1, 2)), {"v": "Y"})


if __name__ == "__main__":
    unittest.main(verbosity=2)