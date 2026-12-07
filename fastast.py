# -*- coding: utf-8 -*-
"""fastast.py — 一个文件只 parse 一次，一棵树只 walk 一次。

toollint 里 6 条 AST 规则（unbound / dead-fallback / polygon-fan / atomic-tmp /
silent-broad-except / hardcoded-asset-name）各自 `ast.parse` 同一批 382 个 .py、
再各自 `ast.walk`，实测解析 2292 次、遍历十几次 —— 判据完全一样，纯重复劳动。

记账按**内容 sha**（不是路径）：规则里本来就有「写一版再读回来」的文件，
按 sha 记账时新旧内容天然是两个键，不会像按路径那样串味。

顺序保证：`walk()` 第一次就是 `list(ast.walk(tree))`（BFS 序），之后原样复用，
所以规则输出行序与改造前一致 —— 这一点由 `gate_snap` 的逐字对拍钉住。
"""
from __future__ import annotations

import ast
import hashlib
import warnings

_TREES: dict[str, ast.AST] = {}
_NODES: dict[int, list[ast.AST]] = {}
STATS = {"parse_calls": 0, "parse_real": 0, "walk_calls": 0, "walk_real": 0}


def parse(src: str, path: str = "<src>") -> ast.AST:
    STATS["parse_calls"] += 1
    k = hashlib.sha1(src.encode("utf-8", "replace")).hexdigest()
    tree = _TREES.get(k)
    if tree is None:
        with warnings.catch_warnings():
            # 老脚本里的 `\m`/`\p` 转义会刷 SyntaxWarning；这里吞掉，与候原 toollint 口径一致
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(src, filename=path)
        _TREES[k] = tree
        STATS["parse_real"] += 1
    return tree


_BY_TYPE: dict[int, dict[type, list]] = {}


def by_type(tree: ast.AST) -> dict[type, list]:
    """{节点类型 → 节点列表}：规则只碰自己关心的几类，不必对全树逐个 isinstance。"""
    idx = _BY_TYPE.get(id(tree))
    if idx is None:
        idx = {}
        for n in walk(tree):
            idx.setdefault(type(n), []).append(n)
        _BY_TYPE[id(tree)] = idx
    return idx


def walk(tree: ast.AST) -> list[ast.AST]:
    STATS["walk_calls"] += 1
    nodes = _NODES.get(id(tree))
    if nodes is None:
        nodes = list(ast.walk(tree))
        _NODES[id(tree)] = nodes
        STATS["walk_real"] += 1
    return nodes
