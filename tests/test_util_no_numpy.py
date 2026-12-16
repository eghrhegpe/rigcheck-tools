# -*- coding: utf-8 -*-
"""test_util_no_numpy.py — `stretch_stats` 的纯 stdlib 兜底必须与 numpy 路径同值。

为什么要有兜底：`rigcheck_util` 在 import 期就被 `run.py`/`status_scan` 引用，
它一旦硬 import numpy，任何没装 numpy 的环境连 `--help` 都起不来。
兜底只在 numpy 缺失时启用，但**读数进台账**，两条实现必须逐值相同。

（全链路仍需要 numpy —— `core/geom.py` 等用真数组；这条只是让「缺 numpy」的报错
  出现在真正需要它的功能上，而不是启动期。依赖声明见 pyproject.toml。）
"""
from __future__ import annotations

import json
import random
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from rigcheck_util import _stretch_stats_py, stretch_stats   # noqa: E402


class TestStretchParity(unittest.TestCase):

    def test_help_without_site_packages(self):
        result = subprocess.run([sys.executable, "-S", str(HERE / "run.py"), "--help"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("quickcheck", result.stdout)

    def test_random_edges_agree(self):
        rng = random.Random(20261213)
        for _ in range(8):
            n = rng.randint(1, 400)
            l0 = [rng.uniform(0.0005, 0.06) for _ in range(n)]
            l1 = [v * rng.uniform(0.9, 3.0) for v in l0]
            fast, slow = stretch_stats(l0, l1), _stretch_stats_py(l0, l1)
            for k in ("stretch_p99", "stretch_max", "abs_p99_mm", "abs_max_mm"):
                self.assertAlmostEqual(fast[k], slow[k], places=9, msg=k)
            for k in ("edges_ge_thr", "edges_lt_thr", "fell_back"):
                self.assertEqual(fast[k], slow[k], msg=k)

    def test_all_short_edges_fallback_same(self):
        l0, l1 = [0.001, 0.002, 0.0005], [0.004, 0.003, 0.001]
        fast, slow = stretch_stats(l0, l1), _stretch_stats_py(l0, l1)
        self.assertTrue(fast["fell_back"] and slow["fell_back"])
        self.assertAlmostEqual(fast["abs_p99_mm"], slow["abs_p99_mm"], places=9)

    def test_empty_input_same(self):
        fast, slow = stretch_stats([], []), _stretch_stats_py([], [])
        for k, v in fast.items():
            if isinstance(v, float) and v != v:      # NaN
                self.assertTrue(slow[k] != slow[k], k)
            else:
                self.assertEqual(v, slow[k], k)

    def test_numpy_declared_as_dependency(self):
        """全链路要 numpy：别让「可选」写在文档里、装的时候却没装。"""
        import tomllib
        py = tomllib.loads((HERE / "pyproject.toml").read_text(encoding="utf-8"))
        deps = " ".join(py["project"].get("dependencies", []))
        self.assertIn("numpy", deps)


if __name__ == "__main__":
    unittest.main(verbosity=2)
