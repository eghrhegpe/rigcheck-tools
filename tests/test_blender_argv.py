# -*- coding: utf-8 -*-
"""test_blender_argv.py — Blender argv 构造的唯一实现：顺序/标志/类型边界。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from infrastructure.registry.blender_path import blender_argv  # noqa: E402


def test_basic_order_and_args():
    cmd = blender_argv("blender", "script.py", "a", 2, Path("b.blend"), exit_code="1")
    assert cmd == ["blender", "-b", "--python-exit-code", "1",
                   "-P", "script.py", "--", "a", "2", "b.blend"], cmd
    assert cmd.index("--python-exit-code") < cmd.index("-P")


def test_flag_variants_and_none_exit():
    cmd = blender_argv(Path("/opt/blender"), Path("/x/s.py"), blend=Path("/x/a.blend"),  # noqa: B2
                       factory_startup=True, exit_code=None, python_flag="--python")  # noqa: B2
    assert cmd == ["/opt/blender", "-b", "--factory-startup", "/x/a.blend",  # noqa: B2
                   "--python", "/x/s.py", "--"], cmd  # noqa: B2


def test_exit_code_before_python_flags():
    for flag in ("-P", "--python"):
        cmd = blender_argv("blender", "s.py", exit_code=2, python_flag=flag)
        assert cmd.index("--python-exit-code") < cmd.index(flag), cmd
        assert cmd[cmd.index("--python-exit-code") + 1] == "2"


def test_separator_and_empty_args():
    cmd = blender_argv("blender", "s.py", separator=False)
    assert cmd == ["blender", "-b", "--python-exit-code", "1", "-P", "s.py"], cmd


def test_python_expr_before_script_flag():
    cmd = blender_argv("blender", "s.py", "a", exit_code="1", python_flag="--python",
                       python_expr="import addon_utils")
    assert cmd == ["blender", "-b", "--python-exit-code", "1",
                   "--python-expr", "import addon_utils", "--python", "s.py", "--", "a"], cmd
    assert cmd.index("--python-exit-code") < cmd.index("--python")


def test_expr_only_without_script():
    cmd = blender_argv("blender", blend="x.blend", exit_code=None, python_expr="import bpy")
    assert cmd == ["blender", "-b", "x.blend", "--python-expr", "import bpy"], cmd
    try:
        blender_argv("blender", None, "arg", python_expr="x")
    except ValueError:
        pass
    else:
        raise AssertionError("script=None 传脚本参数应报错")


test_basic_order_and_args()
test_flag_variants_and_none_exit()
test_exit_code_before_python_flags()
test_separator_and_empty_args()
test_python_expr_before_script_flag()
test_expr_only_without_script()
print("blender_argv 全过")
