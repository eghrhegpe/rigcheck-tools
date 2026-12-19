"""test_dead_defs.py — 规则 29：重复 def 静默覆盖 / return 之后的死代码（2026-12-12）。"""
import sys, tempfile, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import toollint_rules as T


class DeadDefs(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def w(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def test_duplicate_def_in_same_scope(self):
        self.w("a.py", "def f():\n    return 1\n\ndef f():\n    return 2\n")
        hits = T.dead_defs(self.root)
        self.assertTrue(any("dup-def" in h[2] for h in hits), hits)

    def test_same_name_different_class_is_fine(self):
        self.w("b.py", "class A:\n    def f(self):\n        pass\n\nclass B:\n    def f(self):\n        pass\n")
        self.assertEqual(T.dead_defs(self.root), [])

    def test_unreachable_after_raise(self):
        self.w("c.py", "def f():\n    raise SystemExit(0)\n    print('PASS')\n")
        hits = T.dead_defs(self.root)
        self.assertTrue(any("unreach" in h[2] for h in hits), hits)

    def test_docstring_after_return_not_flagged(self):
        self.w("d.py", "def f():\n    return 1\n    '这是说明串不是死代码'\n")
        self.assertEqual(T.dead_defs(self.root), [])


if __name__ == "__main__":
    unittest.main()
