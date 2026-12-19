"""test_mixed_return.py — 规则 31：同函数裸 return 与返回值混用。"""
import sys, tempfile, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import toollint_rules as T


class MixedReturn(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def w(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def test_nested_returns_belong_only_to_the_inner_scope(self):
        self.w("nested.py", "def outer():\n    async def inner(x):\n"
               "        if x:\n            return 1\n        return\n    return\n")
        hits = T.mixed_return(self.root)
        self.assertEqual(len(hits), 1, hits)
        self.assertIn("inner()", hits[0][2])

    def test_mixed_flagged(self):
        self.w("a.py", "def f(x):\n    if not x:\n        return\n    return 1.0\n")
        hits = T.mixed_return(self.root)
        self.assertEqual(len(hits), 1, hits)

    def test_all_bare_clean(self):
        self.w("b.py", "def f(x):\n    if not x:\n        return\n    return\n")
        self.assertEqual(T.mixed_return(self.root), [])

    def test_all_valued_clean(self):
        self.w("c.py", "def f(x):\n    if not x:\n        return None\n    return 1.0\n")
        self.assertEqual(T.mixed_return(self.root), [])

    def test_test_files_skipped(self):
        self.w("test_x.py", "def f(x):\n    if not x:\n        return\n    return 1\n")
        self.assertEqual(T.mixed_return(self.root), [])


if __name__ == "__main__":
    unittest.main()
