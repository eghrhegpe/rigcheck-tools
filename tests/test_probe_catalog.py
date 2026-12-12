"""test_probe_catalog.py — 摸牌目录的自检：每种形状造一个必中、一个不该中的（2026-12-12）。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import probe_catalog as PC


class Catalog(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)

    def tearDown(self):
        self.td.cleanup()

    def _w(self, rel, src):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(src, encoding="utf-8")

    def test_each_shape_detected_once(self):
        self._w("a.py", "def f(x=[]):\n    try:\n        pass\n    except:\n        pass\n"
                        "assert 1\nr = eval('1')\n"
                        "def g():\n    import subprocess\n    subprocess.run('ls', shell=True)\n")
        self._w("b.py", 'D = {"a": 1, "a": 2}\n')
        got = PC.scan(self.root)
        self.assertEqual(len(got["mutable-default"]), 1)
        self.assertEqual(len(got["bare-except"]), 1)
        self.assertEqual(len(got["assert-in-lib"]), 1)
        self.assertEqual(len(got["eval-exec"]), 1)
        self.assertEqual(len(got["shell-true"]), 1)
        self.assertEqual(len(got["dup-dict-key"]), 1)

    def test_tests_are_immune_to_assert_rule(self):
        self._w("tests/test_x.py", "assert True\n")
        self.assertEqual(PC.scan(self.root)["assert-in-lib"], [])

    def test_clean_file_is_silent(self):
        self._w("c.py", "def f(x=None):\n    return x or []\n")
        got = PC.scan(self.root)
        self.assertEqual(sum(len(v) for k, v in got.items() if not k.startswith("_")), 0)

    def test_syntax_error_file_is_not_a_crash(self):
        self._w("bad.py", "def (:\n")
        got = PC.scan(self.root)
        self.assertEqual(got["_files"], 1)


if __name__ == "__main__":
    unittest.main()
