"""test_selftest_envmiss.py — 「没跑成」只认测试没起来，不认文本里出现缺模块（2026-12-12）。

真树踩坑（用 hello-3dneko 做外部对照时顺手审出来的）：旧判据是
`rc != 0 且输出里出现 "ModuleNotFoundError: No module named 'x'"` → 归 env-miss。
于是任何**测试体里的懒导入**一崩，整件就被读成「缺环境、未跑」，一条真红永远不进红桶：
负控实测 rc=1（Ran 1 test / FAILED）被归 skip，`_selftest_verdict` 再从 1 退成 2。

新判据分两步：先看 unittest 有没有自己的总结行（`Ran N tests` / `FAILED (`）——
有就是真跑了，红了就是红；没有才是"没起来"，此时才按缺的模块名分桶。

跑法：python _rigcheck/run.py selftest --only selftest_envmiss
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import run  # noqa: E402


BPY_CRASH = """Traceback (most recent call last):
  File "tests/test_a0.py", line 6, in <module>
    import bpy
ModuleNotFoundError: No module named 'bpy'
"""

LAZY_IMPORT_RED = """Traceback (most recent call last):
  File "tests/t.py", line 5, in test_lazy
    import no_such_optional_dep
ModuleNotFoundError: No module named 'no_such_optional_dep'

----------------------------------------------------------------------
Ran 1 test in 0.001s

FAILED (errors=1)
"""

LAZY_BPY_RED = """ModuleNotFoundError: No module named 'bpy'

----------------------------------------------------------------------
Ran 3 tests in 0.010s

FAILED (errors=1)
"""

SKIP_SHIM = """Traceback (most recent call last):
  File "tests/test_bind_flow.py", line 9, in <module>
    import bpy
ModuleNotFoundError: No module named 'bpy'

During handling of the above exception, another exception occurred:
unittest.case.SkipTest: 缺 bpy：本机没有 Blender 侧运行时
"""


class SelftestEnvmіss(unittest.TestCase):
    def test_import_time_bpy_is_skip(self):
        self.assertEqual(run._selftest_classify(1, BPY_CRASH), ("skip", "bpy"))

    def test_skip_shim_is_still_skip(self):
        self.assertEqual(run._selftest_classify(1, SKIP_SHIM), ("skip", "bpy"))

    def test_lazy_import_failure_is_red(self):
        self.assertEqual(run._selftest_classify(1, LAZY_IMPORT_RED), ("bad", None))

    def test_lazy_bpy_failure_is_red_too(self):
        self.assertEqual(run._selftest_classify(1, LAZY_BPY_RED), ("bad", None))

    def test_pass_is_ok(self):
        self.assertEqual(run._selftest_classify(0, "Ran 2 tests in 0.1s\n\nOK"), ("ok", None))

    def test_verdict_of_single_red_stays_1(self):
        # 红桶非空时 rc 必须是 1——旧判据会走到 2（"没判成"），读起来像环境问题
        rc, _line = run._selftest_verdict(10, ["t.py"], [])
        self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
