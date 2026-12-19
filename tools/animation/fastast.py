# -*- coding: utf-8 -*-
"""tools/animation/fastast.py — 一个文件只 parse 一次，一棵树只 walk 一次。

toollint 里 6 条 AST 规则（unbound / dead-fallback / polygon-fan / atomic-tmp /
silent-broad-except / hardcoded-asset-name）各自 `ast.parse` 同一批 382 个 .py、
再各自 `ast.walk`，实测解析 2292 次、遍历十几次 —— 判据完全一样，纯重复劳动。

记账按**内容 sha**（不是路径）：规则里本来就有「写一版再读回来」的文件，
按 sha 记账时新旧内容天然是两个键，不会像按路径那样串味。

顺序保证：`walk()` 第一次就是 `list(ast.walk(tree))`（BFS 序），之后原样复用，
所以规则输出行序与改造前一致 —— 这一点由 `gate_snap` 的逐字对拍钉住。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/animation)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import ast
import warnings

from paths_hash import text_digest  # 摘要唯一实现

_TREES: dict[str, ast.AST] = {}
_NODES: dict[int, list[ast.AST]] = {}
STATS = {"parse_calls": 0, "parse_real": 0, "walk_calls": 0, "walk_real": 0}


def parse(src: str, path: str = "<src>") -> ast.AST:
    STATS["parse_calls"] += 1
    k = text_digest(src, "sha1", errors="replace")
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


def uses_bpy(src: str, path: str = "<src>") -> bool:
    r"""文件是否真的依赖 bpy（AST 级），取代全文正则——2026-12-08 三代理审查钉的根因：
    `\bimport\s+bpy\b` 会命中 docstring 字面（12 件误判 blender，含 joints_from_skeleton_core），
    又漏掉 `import sys, os, bpy` 逗号形态（2 件漏判）。

    回退与旧 `_imports_bpy` 同口径：SyntaxError 按旧正则判；runpy 包装器（glb_probe/
    gen3d_drive）经被包装件间接用 bpy，按「碰 bpy」判——台账 blender_script 吻合。
    bpy 与 runpy 都只认**真 import 节点**，本函数自己的文档字面不会命中自己（实测过）。
    """
    import re
    try:
        tree = parse(src, path)
    except SyntaxError:
        return bool(re.search(r"\bimport\s+bpy\b", src))
    has_runpy = False
    for n in walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name == "bpy" or a.name.startswith("bpy."):
                    return True
                if a.name == "runpy":
                    has_runpy = True
        elif isinstance(n, ast.ImportFrom):
            if (n.module or "") == "bpy" or (n.module or "").startswith("bpy."):
                return True
            if (n.module or "") == "runpy":
                has_runpy = True
    return has_runpy


def uses_bpy_top(src: str, path: str = "<src>") -> bool:
    r"""文件**模块顶层**是否 import bpy（含 `import sys, os, bpy` 逗号形态）。

    与 `uses_bpy` 的差别只有一个：函数内的延迟 `import bpy` 不算。这个口径给
    `toollint/blender-dep` 用——runner 声明 `py`/`module`/`lib` 说的是「被进程内 import 时
    会不会当场要 bpy」，函数内延迟导入是安全的双模写法（2026-12-12 pen_ruler 实测：
    顶层干净、只在量穿透的函数里 import，被判成「说 py 却 import bpy」属假阳性）。
    """
    import re
    try:
        tree = parse(src, path)
    except SyntaxError:
        return bool(re.search(r"(?m)^\s*import\s+[\w,\s]*\bbpy\b", src))
    for n in getattr(tree, "body", []):
        if isinstance(n, ast.Import) and any(a.name.split(".")[0] == "bpy" for a in n.names):
            return True
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "bpy":
            return True
    return False
