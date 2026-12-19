# -*- coding: utf-8 -*-
"""AST 不可达语句扫描共享实现：probe_syntax 与 toollint_rules 共用。"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.astscan import exit_call_name, main_guard_ids, unreachable_after_stop  # noqa: E402


def _pairs(src):
    tree = ast.parse(src)
    return [(type(st).__name__, nxt.lineno, ast.unparse(nxt)) for st, nxt in unreachable_after_stop(tree)]


def test_basic_and_nested():
    got = _pairs('''def f():
    return 1
    x = 2
def g():
    if ok:
        raise ValueError()
        y = 3
''')
    assert got == [("Return", 3, "x = 2"), ("Raise", 7, "y = 3")], got


def test_docstring_style_constant_is_skipped_then_break():
    # return 后的字符串常量跳过；同一 body 后续 STOP 仍可命中；每个 body 只报首个
    got = _pairs('''def f():
    return 1
    "doc placeholder"
    raise E()
    a = 0
    b = 1
''')
    assert got == [("Raise", 5, "a = 0")], got


def test_no_stop_and_custom_walk():
    assert _pairs("x = 1\ny = 2\n") == []
    tree = ast.parse("while ok:\n    break\n    z = 1\n")
    # 自定义 walk 只要可调用即可
    # 自定义 walk 用仓内 fastast（tools/animation/fastast.py）——它与 Blender 自带的
    # 同名模块同名不同物：CI 无 Blender，旧写法在干净检出下 ModuleNotFoundError。
    from tools.animation import fastast
    got = [(type(st).__name__, nxt.lineno) for st, nxt in unreachable_after_stop(tree, lambda t: fastast.walk(t))]
    assert got == [("Break", 3)], got


def test_main_guard_and_exit_call_helpers():
    tree = ast.parse('''
if __name__ == "__main__":
    exit(1)
input()
if flag:
    sys.exit(2)
''')
    mains = main_guard_ids(tree)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    got = [(exit_call_name(n), id(n) in mains) for n in calls]
    assert got == [("input", False), ("exit", True), ("sys.exit", False)], got
    assert exit_call_name("not a call") is None


CASES = [("基本与嵌套 body", test_basic_and_nested),
         ("常量占位跳过与 break", test_docstring_style_constant_is_skipped_then_break),
         ("无 STOP 与自定义 walk", test_no_stop_and_custom_walk),
         ("主守卫与 exit/input 识别", test_main_guard_and_exit_call_helpers)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("astscan 共享 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
