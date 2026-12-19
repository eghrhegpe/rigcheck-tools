"""test_open_without_with.py — 规则：`open()` 不在 with 里只拦增量（2026-12-12）。

形状来自 §二十四 第二轮：本仓 407 处 `open(p).read()` 一行流（CPython 靠引用计数关，
PyPy / -W error::ResourceWarning 下就是泄漏），参考仓 0 处。存量太大不能一次改完，
按 `name_lint_baseline` 的成熟范式：**按文件计数的冻结清单 + 只拦增量 + 减少时提示收紧**。
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.lint import toollint_rules as T


class OpenWithoutWith(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "leak.py").write_text(
            "def f(p):\n    return open(p, encoding='utf-8').read()\n", encoding="utf-8")
        (self.root / "clean.py").write_text(
            "def g(p):\n    with open(p, encoding='utf-8') as fh:\n        return fh.read()\n",
            encoding="utf-8")

    def tearDown(self):
        self.td.cleanup()

    def test_six_levels_and_async_with(self):
        probe = self.root / "depth.py"
        probe.write_text("async def f():\n    async with manager():\n"
                         "        a(b(c(d(open('near')))))\n"
                         "        a(b(c(d(e(open('far'))))))\n", encoding="utf-8")
        hits = T.open_without_with(self.root, only={probe.name})
        self.assertEqual([(p, line) for p, line, _ in hits], [(probe.name, 4)])

    def test_detects_bare_open_only(self):
        hits = T.open_without_with(self.root)
        self.assertEqual([h[0] for h in hits], ["leak.py"])

    def test_baseline_freezes_existing_counts(self):
        r = T.check_open_without_with(self.root, frozen={"leak.py": 1, "clean.py": 0})
        self.assertEqual(r["new"], [], f"冻结 1 处时不该报新增：{r}")
        self.assertEqual(r["debt"], 1)

    def test_increase_over_baseline_is_new(self):
        (self.root / "leak.py").write_text(
            "def f(p):\n    a = open(p).read()\n    b = open(p).read()\n    return a + b\n",
            encoding="utf-8")
        r = T.check_open_without_with(self.root, frozen={"leak.py": 1})
        self.assertEqual(len(r["new"]), 1, f"超基线的一处必须报：{r}")

    def test_brand_new_file_is_new(self):
        (self.root / "fresh.py").write_text("print(open('x').read())\n", encoding="utf-8")
        r = T.check_open_without_with(self.root, frozen={"leak.py": 1})
        self.assertEqual(len(r["new"]), 1)

    def test_shrunk_baseline_is_reported(self):
        r = T.check_open_without_with(self.root, frozen={"leak.py": 3, "clean.py": 0})
        self.assertIn("leak.py", r["shrunk"], f"存量减少要提示收紧清单：{r}")

    def test_clean_tree_is_silent(self):
        r = T.check_open_without_with(self.root, frozen={"leak.py": 1})
        self.assertEqual(r["new"], [])
        self.assertEqual(len(r["shrunk"]), 0)


if __name__ == "__main__":
    unittest.main()
