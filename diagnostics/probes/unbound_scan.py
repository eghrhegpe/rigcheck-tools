# AI生成
"""diagnostics/probes/unbound_scan.py — 静态抓「只读从未绑定」的名字（NameError 类回归）。

动因：`e85b670`（R16 收敛，2026-11-30）把 `tripo_move_to_sym.py` 的挂轨循环换成
`riglib.nla_add()`，循环里删了 `fr = act.frame_range`，但紧跟的 print 仍读 `fr`
→ 一跑就 NameError。`py_compile` / 现有 toollint 全绿，因为语法没问题、只是名字没绑。
这是「收敛时删了赋值、留下消费」的典型形状，纯静态可抓。

口径：**按整个文件**收集绑定名（模块级 + 任意函数体内的 Store/参数/import/def），
再扫 Load 用法。跨函数误报会有（别处的同名局部变量算已绑），所以宁可漏报不误删——
这里只做人读复核清单，不做硬红闸。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
from pathlib import Path

import ast
from tools.animation import fastast
import builtins
import sys

BUILTIN = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__spec__", "__loader__",
                                "__package__", "__builtins__", "__debug__"}
DYNAMIC = ("exec", "eval", "globals", "locals", "vars", "setattr")


def bound_names(tree: ast.AST) -> set[str]:
    out: set[str] = set()
    idx = fastast.by_type(tree)

    def add_target(t):
        if isinstance(t, ast.Name):
            out.add(t.id)
        elif isinstance(t, (ast.Tuple, ast.List)):
            for e in t.elts:
                add_target(e)
        elif isinstance(t, ast.Starred):
            add_target(t.value)

    for n in idx.get(ast.Name, ()):
        if isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)
    for n in idx.get(ast.arg, ()):            # 所有形参节点都在这里（含 lambda / vararg / kwarg）
        out.add(n.arg)
    for t in (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef):
        for n in idx.get(t, ()):
            out.add(n.name)
    for t in (ast.Import, ast.ImportFrom):
        for n in idx.get(t, ()):
            for al in n.names:
                out.add(al.asname or al.name.split(".")[0])
    for n in idx.get(ast.ExceptHandler, ()):
        if n.name:
            out.add(n.name)
    for t in (ast.Global, ast.Nonlocal):
        for n in idx.get(t, ()):
            out.update(n.names)
    for n in idx.get(ast.comprehension, ()):
        add_target(n.target)
    for n in idx.get(ast.withitem, ()):
        if n.optional_vars is not None:
            add_target(n.optional_vars)
    for n in idx.get(ast.MatchAs, ()):
        if n.name:
            out.add(n.name)
    for n in idx.get(ast.MatchStar, ()):
        if n.name:
            out.add(n.name)
    for n in idx.get(ast.MatchMapping, ()):
        if n.rest:
            out.add(n.rest)
    return out


def scan_file(path: str) -> list[tuple[int, str, str]]:
    src = Path(path).read_text(encoding="utf-8", errors="ignore")
    try:
        tree = fastast.parse(src)
    except SyntaxError as e:
        return [(e.lineno or 0, "SyntaxError", str(e))]
    idx = fastast.by_type(tree)
    if any(any(al.name == "*" for al in n.names) for n in idx.get(ast.ImportFrom, ())):
        return []          # 有 star import → 名字空间不可静态判定，整文件跳过
    bound = bound_names(tree) | BUILTIN
    # `from __future__ import annotations` 时注解不求值，注解里的未绑定名不会 NameError
    # （2026-12-06 实测假红：mesh_topology.py 的 `str | Path` 依赖同文件 future 导入，Path 未 import）
    ann_only = set()
    if any(n.module == "__future__" and any(a.name == "annotations" for a in n.names)
           for n in idx.get(ast.ImportFrom, ())):
        ann = []
        for t in (ast.FunctionDef, ast.AsyncFunctionDef):
            for n in idx.get(t, ()):
                a = n.args
                for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                    if arg is not None and arg.annotation is not None:
                        ann.append(arg.annotation)
                if n.returns is not None:
                    ann.append(n.returns)
        for n in idx.get(ast.AnnAssign, ()):
            if n.annotation is not None:
                ann.append(n.annotation)
        for node in ann:
            ann_only |= {id(x) for x in ast.walk(node)}
    hits = []
    seen = set()
    lines = src.splitlines()          # 只切一次：原来每命中一条就把整个文件再 split 一遍
    for n in idx.get(ast.Name, ()):
        if isinstance(n.ctx, ast.Load) and n.id not in bound and id(n) not in ann_only:
            if (n.lineno, n.id) in seen:     # 同一行读两次（`fr[0]`/`fr[1]`）只报一条
                continue
            seen.add((n.lineno, n.id))
            hits.append((n.lineno, n.id, lines[n.lineno - 1].strip()[:90]))
    return hits


def main() -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    files = sys.argv[1:]
    total = 0
    for f in files:
        for ln, name, snippet in scan_file(f):
            print(f"{f}:{ln}: UNBOUND {name} — {snippet}")
            total += 1
    print(f"扫描 {len(files)} 个文件，未绑定名字 {total} 处")
    return 0


if __name__ == "__main__":
    sys.exit(main())
