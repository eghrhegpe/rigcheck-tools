"""test_except_pass.py — 规则 28：`except …: pass` 吞失败（2026-12-12，存量 97 处冻结）。"""
import sys, tempfile, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import toollint_rules as T


class ExceptPass(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "bad.py").write_text(
            "def f():\n    try:\n        g()\n    except (AttributeError, TypeError):\n        pass\n",
            encoding="utf-8")
        (self.root / "good.py").write_text(
            "def f():\n    try:\n        g()\n    except ValueError as e:\n        print('skip', e)\n",
            encoding="utf-8")

    def tearDown(self):
        self.td.cleanup()

    def test_detects_pass_only_handler(self):
        hits = T.except_pass(self.root)
        self.assertEqual([h[0] for h in hits], ["bad.py"], hits)

    def test_handler_with_body_is_clean(self):
        self.assertNotIn("good.py", [h[0] for h in T.except_pass(self.root)])

    def test_baseline_only_blocks_increase(self):
        r = T.check_except_pass(self.root, frozen={"bad.py": 1})
        self.assertEqual(r["new"], [])
        (self.root / "bad.py").write_text(
            "def f():\n    try:\n        g()\n    except KeyError:\n        pass\n"
            "    try:\n        h()\n    except KeyError:\n        pass\n", encoding="utf-8")
        r2 = T.check_except_pass(self.root, frozen={"bad.py": 1})
        self.assertEqual(len(r2["new"]), 1)

    def test_shrunk_reported(self):
        r = T.check_except_pass(self.root, frozen={"bad.py": 4})
        self.assertIn("bad.py", r["shrunk"])


if __name__ == "__main__":
    unittest.main()
