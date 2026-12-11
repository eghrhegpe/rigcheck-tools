# -*- coding: utf-8 -*-
"""`run._selftest_verdict` 的三桶读数（2026-12-11，§10.6 第 3 条）。

旧版把「缺依赖没跑」从分母里减掉，于是 9 个测试一行没执行，汇总照样印「整批通过」。
本文件钉住三件事：
1. 分母永远是全部测试件；
2. 「只缺依赖、没有红」→ rc=2（没判成），不是 0；
3. 有红就是 1，哪怕同时也有未跑（红更急）。
"""
import pathlib
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
if not (HERE / "run.py").is_file():
    HERE = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import run  # noqa: E402


class VerdictTest(unittest.TestCase):
    def test_all_judged_all_pass(self):
        rc, line = run._selftest_verdict(330, [], [])
        self.assertEqual(rc, 0)
        self.assertIn("判了 330/330", line)
        self.assertIn("通过 330/330", line)

    def test_blender_only_missing_keeps_zero_but_says_coverage(self):
        """只缺 Blender 专属模块：本机永远跑不了（另有容器），rc=0 但覆盖数照实印。"""
        rc, line = run._selftest_verdict(330, [], [("a.py", "bpy"), ("b.py", "mathutils")])
        self.assertEqual(rc, 0)
        self.assertIn("判了 328/330", line)
        self.assertIn("通过 328/328", line)

    def test_missing_local_module_is_refused(self):
        """缺本机可装的模块（numpy/PIL）= 没判成，必须 2。"""
        rc, _ = run._selftest_verdict(330, [], [("a.py", "numpy")])
        self.assertEqual(rc, 2)

    def test_red_wins_over_unrun(self):
        rc, _ = run._selftest_verdict(330, ["c.py"], [("a.py", "bpy")])
        self.assertEqual(rc, 1)

    def test_denominator_is_total(self):
        _, line = run._selftest_verdict(10, [], [("a.py", "bpy")] * 9)
        self.assertIn("/10", line, "分母不许被「未跑」减掉")


if __name__ == "__main__":
    unittest.main(verbosity=2)
