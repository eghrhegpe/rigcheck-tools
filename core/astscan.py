# -*- coding: utf-8 -*-
"""AST 常用扫描原语：不可达语句（`probe_syntax` 与 `toollint_rules` 共用）。

同一块语句里 `return/raise/continue/break` 之后的非字符串常量首句即永不可达；
字符串常量表达式（docstring 式占位）按既有口径跳过，继续找后续的 STOP。
"""
from __future__ import annotations

import ast

STOP = (ast.Return, ast.Raise, ast.Continue, ast.Break)


def unreachable_after_stop(tree, walk=None):
    """生成 `(stop_stmt, next_stmt)`：按 `walk(tree)` 顺序，每个 body 最多报首个不可达点。"""
    walk = walk or ast.walk
    for node in walk(tree):
        body = getattr(node, "body", None)
        if not isinstance(body, list):
            continue
        for i, st in enumerate(body[:-1]):
            if isinstance(st, STOP):
                nxt = body[i + 1]
                if isinstance(nxt, ast.Expr) and isinstance(nxt.value, ast.Constant):
                    continue
                yield st, nxt
                break


def main_guard_ids(tree, walk=None):
    """返回 `if ...main...:` 分支内节点 id 集合（用于排除主守卫里的 exit/input）。"""
    walk = walk or ast.walk
    mains = set()
    for n in walk(tree):
        if isinstance(n, ast.If) and "main" in ast.unparse(n.test):
            for sub in walk(n):
                mains.add(id(sub))
    return mains


def exit_call_name(call):
    """识别 `input()/quit()/exit()/sys.exit()` 调用，返回名字；其他返回 None。"""
    if not isinstance(call, ast.Call):
        return None
    if isinstance(call.func, ast.Name) and call.func.id in ("input", "quit", "exit"):
        return call.func.id
    if isinstance(call.func, ast.Attribute) and call.func.attr == "exit" \
            and isinstance(call.func.value, ast.Name) and call.func.value.id == "sys":
        return "sys.exit"
    return None
