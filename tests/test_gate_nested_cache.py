"""D9：doctor 内部分项能不能吃到「单独跑那条闸门」写的判词缓存。

失败模式才是重点——不是「慢」，而是**两层缓存串味**：外层 doctor 命中旧判词、
内层又写一份同名键，下次单独跑那条闸门拿到的是「另一次盘面」的输出。
所以这里钉三件事：
  ① 单独跑 docslint 写的缓存，doctor 内部调 docslint 时必须命中（不再算）；
  ② `--fix` / `--no-cache` 一律直跑（会改盘的东西不许进缓存）；
  ③ 非默认 `--path` 直跑（键里没有路径，两个根会串味）。
"""
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from infrastructure.ci import gate_cache  # noqa: E402
import run  # noqa: E402


def _A(path=None, **kw):
    return types.SimpleNamespace(path=str(path or (Path(run.HERE).parent)), no_cache=False, **kw)


class NestedCache(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self._old_dir, self._old_key = gate_cache.CACHE_DIR, gate_cache.tree_key
        gate_cache.CACHE_DIR = Path(self._dir.name)
        gate_cache.tree_key = lambda scope=None, paths=None: "FIXEDKEY"
        self.calls = {"doc": 0, "doctor": 0}

    def tearDown(self):
        gate_cache.CACHE_DIR = self._old_dir
        gate_cache.tree_key = self._old_key

    def _doc(self):
        self.calls["doc"] += 1
        print("DOC-OUTPUT")
        return 1

    def test_nested_docslint_reuses_single_run_cache(self):
        a = _A()
        run._gate("docslint", a, self._doc)          # 单独跑一次：写缓存
        self.assertEqual(self.calls["doc"], 1)
        self.calls["doc"] = 0

        def doctor_fn():
            self.calls["doctor"] += 1
            return run._gate("docslint", a, self._doc)   # doctor 内部同一闸门

        rc = run._gate("doctor", a, doctor_fn)
        self.assertEqual(rc, 1)
        self.assertEqual(self.calls["doc"], 0, "doctor 内部没吃到单独跑写的 docslint 缓存")

    def test_fix_bypasses_cache(self):
        a = _A(fix=True)
        run._gate("docslint", a, self._doc)
        run._gate("docslint", a, self._doc)
        self.assertEqual(self.calls["doc"], 2, "--fix 会改盘，不许复用判词")

    def test_nondefault_path_bypasses_cache(self):
        a = _A(path="/tmp/some-other-root")
        run._gate("docslint", a, self._doc)
        run._gate("docslint", a, self._doc)
        self.assertEqual(self.calls["doc"], 2, "键不含 path，非默认根必须直跑")

    def test_no_cache_bypasses(self):
        a = _A()
        a.no_cache = True
        run._gate("docslint", a, self._doc)
        run._gate("docslint", a, self._doc)
        self.assertEqual(self.calls["doc"], 2)


if __name__ == "__main__":
    unittest.main(verbosity=2)
