# -*- coding: utf-8 -*-
"""test_cli_guarded.py — §三十 30.4 验收：CLI 坏参数下必须「提示 + rc=2」，不是一整屏栈。

判据与 fuzz_census 同一把尺子：喂 `@@@`（不存在的路径），rc ∈ {0,1,2} 且 stderr 无 `Traceback`。
另加 exit_cli 本体的三条单元断言（映射 / 不吞真 bug / rc 透传）。
"""
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
sys.path.insert(0, str(TOOL))

from rigcheck_util import exit_cli  # noqa: E402


def _run(script, arg="@@@"):
    return subprocess.run(
        [sys.executable, str(TOOL / script), arg],
        capture_output=True, text=True, timeout=45,
    )


class ExitCliUnit(unittest.TestCase):
    def test_missing_file_maps_to_2(self):
        def boom():
            raise FileNotFoundError(2, "No such file or directory", "@@@")
        self.assertEqual(exit_cli(boom), 2)

    def test_message_is_one_line_and_not_traceback(self):
        import io
        from contextlib import redirect_stderr
        buf = io.StringIO()

        def boom():
            raise FileNotFoundError(2, "No such file or directory", "@@@")
        with redirect_stderr(buf):
            exit_cli(boom)
        err = buf.getvalue()
        self.assertIn("× 输入不存在", err)
        self.assertIn("@@@", err)
        self.assertNotIn("Traceback", err)

    def test_does_not_swallow_real_bugs(self):
        """只拦输入类异常；内部逻辑错必须抛出去，不能被吞成 rc=2。"""
        def bug():
            raise ValueError("内部逻辑算错了")
        with self.assertRaises(ValueError):
            exit_cli(bug)

    def test_rc_passthrough(self):
        self.assertEqual(exit_cli(lambda: 0), 0)
        self.assertEqual(exit_cli(lambda: 1), 1)
        self.assertEqual(exit_cli(lambda: None), 0)


class CliBadArg(unittest.TestCase):
    CASES = [
        "claim_scope.py",       # __main__ 里 sys.exit(main(...))
        "comment_prune_py.py",  # 裸 main()
        "suspect_render.py",    # 单引号 __main__
        "uv_topology.py",       # 自带 BrokenPipeError 分支
        "xatlas_pack.py",       # 顶层直写、无 __main__（本轮重构出 main）
        "critique_log.py",      # 原来从坏根 rglob 扫全盘、>25s 卡死
    ]

    def test_no_traceback_and_rc_in_0_1_2(self):
        bad = []
        for s in self.CASES:
            r = _run(s)
            if r.returncode not in (0, 1, 2) or "Traceback" in r.stderr:
                bad.append((s, r.returncode, r.stderr[:200]))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
