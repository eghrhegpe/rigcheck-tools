# -*- coding: utf-8 -*-
"""test_blender_argv.py — Blender argv 构造的唯一实现：顺序/标志/类型边界。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from blender_path import blender_argv  # noqa: E402


def test_basic_order_and_args():
    cmd = blender_argv("blender", "script.py", "a", 2, Path("b.blend"), exit_code="1")
    assert cmd == ["blender", "-b", "--python-exit-code", "1",
                   "-P", "script.py", "--", "a", "2", "b.blend"], cmd
    assert cmd.index("--python-exit-code") < cmd.index("-P")


def test_flag_variants_and_none_exit():
    cmd = blender_argv(Path("/opt/blender"), Path("/x/s.py"), blend=Path("/x/a.blend"),
                       factory_startup=True, exit_code=None, python_flag="--python")
    assert cmd == ["/opt/blender", "-b", "--factory-startup", "/x/a.blend",
                   "--python", "/x/s.py", "--"], cmd


def test_exit_code_before_python_flags():
    for flag in ("-P", "--python"):
        cmd = blender_argv("blender", "s.py", exit_code=2, python_flag=flag)
        assert cmd.index("--python-exit-code") < cmd.index(flag), cmd
        assert cmd[cmd.index("--python-exit-code") + 1] == "2"


def test_separator_and_empty_args():
    cmd = blender_argv("blender", "s.py", separator=False)
    assert cmd == ["blender", "-b", "--python-exit-code", "1", "-P", "s.py"], cmd


test_basic_order_and_args()
test_flag_variants_and_none_exit()
test_exit_code_before_python_flags()
test_separator_and_empty_args()
print("blender_argv 全过")
