# AI生成
"""unbound_scan.py — 静态抓「只读从未绑定」的名字（NameError 类回归）。

动因：`e85b670`（R16 收敛，2026-11-30）把 `tripo_move_to_sym.py` 的挂轨循环换成
`riglib.nla_add()`，循环里删了 `fr = act.frame_range`，但紧跟的 print 仍读 `fr`
→ 一跑就 NameError。`py_compile` / 现有 toollint 全绿，因为语法没问题、只是名字没绑。
这是「收敛时删了赋值、留下消费」的典型形状，纯静态可抓。

口径：**按整个文件**收集绑定名（模块级 + 任意函数体内的 Store/参数/import/def），
再扫 Load 用法。跨函数误报会有（别处的同名局部变量算已绑），所以宁可漏报不误删——
这里只做人读复核清单，不做硬红闸。
"""
from __future__ import annotations

import ast
import fastast
import builtins
import sys

BUILTIN = set(dir(builtins)) | {"__file__", "__name__", "__doc__", "__spec__", "__loader__",
                                "__package__", "__builtins__", "__debug__"}
DYNAMIC = ("exec", "eval", "globals", "locals", "vars", "setattr")


def bound_names(tree: ast.AST) -> set[str]:
    out: set[str] = set()

    def add_target(t):
        if isinstance(t, ast.Name):
            out.add(t.id)
        elif isinstance(t, (ast.Tuple, ast.List)):
            for e in t.elts:
                add_target(e)
        elif isinstance(t, ast.Starred):
            add_target(t.value)

    for n in fastast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            out.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(n.name)
            a = n.args if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
            if a:
                for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                    if arg:
                        out.add(arg.arg if hasattr(arg, "arg") else arg)
        elif isinstance(n, ast.Lambda):          # lambda 形参不收集会把每处排序键都报成假阳性
            for arg in [*n.args.posonlyargs, *n.args.args, *n.args.kwonlyargs, n.args.vararg, n.args.kwarg]:
                if arg:
                    out.add(arg.arg if hasattr(arg, "arg") else arg)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for al in n.names:
                out.add(al.asname or al.name.split(".")[0])
        elif isinstance(n, (ast.ExceptHandler,)) and n.name:
            out.add(n.name)
        elif isinstance(n, ast.Global) or isinstance(n, ast.Nonlocal):
            out.update(n.names)
        elif isinstance(n, (ast.comprehension,)):
            add_target(n.target)
        elif isinstance(n, (ast.withitem,)) and n.optional_vars:
            add_target(n.optional_vars)
        elif isinstance(n, ast.MatchAs):
            if n.name:
                out.add(n.name)
        elif isinstance(n, ast.MatchStar):
            if n.name:
                out.add(n.name)
        elif isinstance(n, ast.MatchMapping):
            if n.rest:
                out.add(n.rest)
    return out


def scan_file(path: str) -> list[tuple[int, str, str]]:
    src = open(path, encoding="utf-8", errors="ignore").read()
    try:
        tree = fastast.parse(src)
    except SyntaxError as e:
        return [(e.lineno or 0, "SyntaxError", str(e))]
    if any(isinstance(n, ast.ImportFrom) and any(al.name == "*" for al in n.names) for n in fastast.walk(tree)):
        return []          # 有 star import → 名字空间不可静态判定，整文件跳过
    bound = bound_names(tree) | BUILTIN
    # `from __future__ import annotations` 时注解不求值，注解里的未绑定名不会 NameError
    # （2026-12-06 实测假红：mesh_topology.py 的 `str | Path` 依赖同文件 future 导入，Path 未 import）
    ann_only = set()
    if any(isinstance(n, ast.ImportFrom) and n.module == "__future__"
           and any(a.name == "annotations" for a in n.names) for n in fastast.walk(tree)):
        ann = []
        for n in fastast.walk(tree):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                a = n.args
                for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                    if arg is not None and arg.annotation is not None:
                        ann.append(arg.annotation)
                if n.returns is not None:
                    ann.append(n.returns)
            elif isinstance(n, ast.AnnAssign) and n.annotation is not None:
                ann.append(n.annotation)
        for node in ann:
            ann_only |= {id(x) for x in ast.walk(node)}
    hits = []
    seen = set()
    for n in fastast.walk(tree):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load) and n.id not in bound and id(n) not in ann_only:
            if (n.lineno, n.id) in seen:     # 同一行读两次（`fr[0]`/`fr[1]`）只报一条
                continue
            seen.add((n.lineno, n.id))
            hits.append((n.lineno, n.id, src.splitlines()[n.lineno - 1].strip()[:90]))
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
