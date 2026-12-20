"""test_exit_in_library.py — 规则 32：被 import 的模块里 sys.exit / input。"""
import sys, tempfile, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from infrastructure.lint import toollint_rules as T


class ExitInLibrary(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def w(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")

    def test_exit_in_imported_module_flagged(self):
        self.w("lib_a.py", "import sys\ndef f(ok):\n    if not ok:\n        sys.exit(2)\n")
        self.w("user_b.py", "import lib_a\nlib_a.f(True)\n")
        hits = T.exit_in_library(self.root)
        self.assertEqual([h[0] for h in hits], ["lib_a.py"], hits)

    def test_exit_in_standalone_script_clean(self):
        self.w("solo_c.py", "import sys\nsys.exit(2)\n")
        self.assertEqual(T.exit_in_library(self.root), [])

    def test_exit_under_main_clean(self):
        self.w("lib_d.py", "import sys\nif __name__ == '__main__':\n    sys.exit(1)\n")
        self.w("user_e.py", "import lib_d\n")
        self.assertEqual(T.exit_in_library(self.root), [])

    def test_dotted_import_in_nested_family_flagged(self):
        fam = self.root / "anim"; fam.mkdir()
        (fam / "anim_lib.py").write_text(
            "import sys\ndef f(ok):\n    if not ok:\n        sys.exit(2)\n", encoding="utf-8")
        (fam / "anim_user.py").write_text(
            "from anim.anim_lib import f\nf(True)\n", encoding="utf-8")
        hits = T.exit_in_library(self.root)
        self.assertEqual([h[0] for h in hits], ["anim/anim_lib.py"], hits)

    def test_input_in_library_flagged(self):
        self.w("lib_f.py", "def ask():\n    return input('?')\n")
        self.w("user_g.py", "import lib_f\n")
        hits = T.exit_in_library(self.root)
        self.assertTrue(any("input" in h[2] for h in hits), hits)


if __name__ == "__main__":
    unittest.main()
