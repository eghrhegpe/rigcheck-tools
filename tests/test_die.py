# -*- coding: utf-8 -*-
"""test_die.py — 「拒绝执行」必须是 rc=2，不能和「判定不通过」的 rc=1 混在一起

`raise SystemExit("字符串")` 的退出码是 1。run.py 里 23 处都这么写，于是
「找不到 glb」「用法错」「缺参」全报 1 —— 与「跑了但没过」同码，调用方分不清。

12-06 起统一走 `_die(msg)`：打印 `× msg` 然后 `SystemExit(2)`。
实测：`deliver` 给一个不存在的 --glb，改前 rc=1、改后 rc=2。
"""
from __future__ import annotations

import io
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import run as runmod  # noqa: E402


class DieIsRc2(unittest.TestCase):
    def test_die_raises_2_and_prints_mark(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            with self.assertRaises(SystemExit) as cm:
                runmod._die("找不到 x.glb")
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("× 找不到 x.glb", buf.getvalue())

    def test_no_bare_systemexit_with_string_left_in_run_py(self):
        """扫源码：run.py 里不该再有 `raise SystemExit("…")`（会退 1）。"""
        src = (HERE / "run.py").read_text(encoding="utf-8")
        self.assertNotIn('raise SystemExit("', src)
        self.assertNotIn("raise SystemExit(f\"", src)

    def test_deliver_missing_glb_is_2(self):
        """端到端：缺 glb 时 deliver 的退出码（曾为 1）。"""
        from unittest import mock
        a = mock.Mock(asset="x", primary_outfit="", blend=str(HERE / "run.py"),
                      glb="/definitely/not/here.glb", out="/tmp/x.json")
        with redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                runmod.cmd_deliver(a)
        self.assertEqual(cm.exception.code, 2)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
