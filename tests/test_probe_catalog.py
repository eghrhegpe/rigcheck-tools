"""test_probe_catalog.py — 摸牌目录的自检：每种形状造一个必中、一个不该中的（2026-12-12）。"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from diagnostics.probes import probe_catalog as PC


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

    def test_round2_shapes(self):
        self._w("r2.py", 'P = "/Users/me/work/a.blend"\n'
                          "fp = open(P)\n"
                          "def f():\n    try:\n        g()\n    except OSError:\n        return None\n"
                          "import random\nx = random.random()\n")
        got = PC.scan(self.root)
        self.assertEqual(len(got["abs-path-literal"]), 1)
        self.assertEqual(len(got["open-without-with"]), 1)
        self.assertEqual(len(got["except-return-none"]), 1)
        self.assertEqual(len(got["unseeded-random"]), 1)

    def test_with_open_and_seed_are_clean(self):
        self._w("ok.py", "import random\nrandom.seed(0)\n"
                         "with open('x') as f:\n    pass\n"
                         "def g():\n    try:\n        h()\n    except OSError:\n        return []\n")
        got = PC.scan(self.root)
        self.assertEqual(got["open-without-with"], [])
        self.assertEqual(got["unseeded-random"], [])
        self.assertEqual(got["except-return-none"], [])

    def test_seeded_variants_are_clean(self):
        """default_rng(2026) / Random(7) 都是定种，不许报未定种（错尺子实例）。"""
        self._w("s1.py", "import numpy as np\nrng = np.random.default_rng(2026)\nx = rng.uniform(0, 1)\n")
        self._w("s2.py", "import random\nr = random.Random(7)\ny = r.random()\n")
        self._w("s3.py", "import numpy as np\nrng = np.random.default_rng()\nz = rng.random()\n")
        got = PC.scan(self.root)
        self.assertEqual(len(got["unseeded-random"]), 1, got["unseeded-random"])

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
