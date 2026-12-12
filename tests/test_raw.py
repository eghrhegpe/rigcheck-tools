# -*- coding: utf-8 -*-
"""test_raw.py — `run.py raw` 通用启动器的分派契约（纯 stdlib，不真起 Blender）

为什么要有：raw 是「11 件有台账、没 parser」的共用入口。它拼错一次命令，
表现是「脚本收到错的参数、打印一下就退出 0」——比崩还难查。所以钉四件事：
① 只认 TOOLS 里的名字；② python 族按名解析文件；③ blender 族要带场景文件；
④ 退出码原样透传（rc=2 是硬失败，不许被吞成 0）。

跑法：`python3 _rigcheck/test_raw.py`（或 `run.py selftest`）
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import run as runmod  # noqa: E402


def _ns(tool, blend=None, rest=None, verbose=False):
    return SimpleNamespace(tool=tool, blend=blend, rest=rest or [], verbose=verbose)


class RawDispatch(unittest.TestCase):
    def test_unknown_tool_is_rc2(self):
        rc = runmod.cmd_raw(_ns("no_such_tool_xyz"))
        self.assertEqual(rc, 2)

    def test_python_runner_passes_tool_name_not_filename(self):
        """run_py 自己按 TOOLS 名解析文件；传 'part_peek.py' 会 KeyError（12-06 实测）。"""
        fake = SimpleNamespace(returncode=0)
        with mock.patch.object(runmod, "run_py", return_value=fake) as m:
            runmod.cmd_raw(_ns("part_peek", rest=["--obj", "x.obj"]))
        name, args = m.call_args[0][0], m.call_args[0][1]
        self.assertEqual(name, "part_peek")
        self.assertEqual(args, ["--obj", "x.obj"])

    def test_blender_runner_gets_blend_and_file(self):
        fake = SimpleNamespace(returncode=0)
        with mock.patch.object(runmod, "run_blender", return_value=fake) as m:
            runmod.cmd_raw(_ns("bone_extent", blend="x.blend", rest=["--all"]))
        kw = m.call_args[1]
        # 族目录化后传给 blender -P 的是带子路径的真实位置；断言文件名而不是整段
        self.assertEqual(Path(m.call_args[0][0]).name, "bone_extent.py")
        self.assertTrue((Path(__file__).resolve().parent.parent / m.call_args[0][0]).is_file())
        self.assertEqual(kw["blend"], "x.blend")
        self.assertEqual(m.call_args[0][1], ["--all"])

    def test_separator_is_stripped(self):
        fake = SimpleNamespace(returncode=0)
        with mock.patch.object(runmod, "run_blender", return_value=fake) as m:
            runmod.cmd_raw(_ns("bone_extent", blend="x.blend", rest=["--", "--all"]))
        self.assertEqual(m.call_args[0][1], ["--all"])

    def test_rc_is_passed_through(self):
        for rc in (0, 1, 2):
            fake = SimpleNamespace(returncode=rc)
            with mock.patch.object(runmod, "run_py", return_value=fake):
                self.assertEqual(runmod.cmd_raw(_ns("part_peek")), rc)

    def test_unsupported_runner_is_rc2(self):
        from rigcheck_tools import TOOLS
        with mock.patch.dict(TOOLS, {"weird": {"file": "weird.py", "runner": "rust"}}):
            self.assertEqual(runmod.cmd_raw(_ns("weird")), 2)

    def test_cli_blend_is_not_swallowed(self):
        """REMAINDER 会把 `--blend X` 吞进 rest → blend=None 空场景（12-06 两次撞）。"""
        fake = SimpleNamespace(returncode=0)
        with mock.patch.object(runmod, "run_blender", return_value=fake) as m:
            rc = runmod.cmd_raw_cli(["bone_extent", "--blend", "x.blend", "--", "--all"])
        self.assertEqual(rc, 0)
        self.assertEqual(m.call_args[1]["blend"], "x.blend")
        self.assertEqual(m.call_args[0][1], ["--all"])

    def test_cli_blend_equals_form(self):
        fake = SimpleNamespace(returncode=0)
        with mock.patch.object(runmod, "run_blender", return_value=fake) as m:
            runmod.cmd_raw_cli(["bone_extent", "--blend=x.blend"])
        self.assertEqual(m.call_args[1]["blend"], "x.blend")

    def test_cli_without_tool_is_rc2(self):
        self.assertEqual(runmod.cmd_raw_cli([]), 2)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    unittest.main(verbosity=2)
