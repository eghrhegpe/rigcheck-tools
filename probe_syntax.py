# -*- coding: utf-8 -*-
"""probe_syntax.py — 语法层"跑到就炸"的六种形状（2026-12-12，第四轮摸牌）。

前几轮摸的是「资源/并发/编码」，这一轮专找**静态可判定、运行时必炸**的形状：
  fmt-arity    `"%s %d" % (a,)` 占位符数量与元组长度不符 → TypeError（print 里最常见）
  dup-def      同作用域重名 def：后一个静默覆盖前一个（前一个的调用点全跑新版）
  unreach      同一块里 return/raise/continue 之后的语句（永远不执行，通常是重构残留）
  join-abs     os.path.join(a, "/abs/x")：第二参是绝对路径 → a 被整个丢弃
  ret-finally  finally 里 return：吞掉异常与返回值
  bare-raise   不在 except 里的裸 raise → RuntimeError: No active exception

用法：python _rigcheck/probe_syntax.py <dir> [--top N]
"""
from __future__ import annotations

import ast
import os
import re
import sys
from pathlib import Path

PCT = re.compile(r"%(?:\([^)]*\))?[#0\- +]*(?:\d+|\*)?(?:\.(?:\d+|\*))?[hlL]?([diouxXeEfFgGcrsa%])")


def iter_py(root: Path):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in (".git", "__pycache__", ".venv", "node_modules", "reports")]
        for fn in fns:
            if fn.endswith(".py"):
                yield Path(dp) / fn


def _parse(p: Path):
    try:
        src = p.read_text(encoding="utf-8", errors="replace")
        return src, ast.parse(src)
    except (SyntaxError, UnicodeDecodeError):
        return None, None


def fmt_arity(root: Path):
    hits = []
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for n in ast.walk(tree):
            if not isinstance(n, ast.BinOp) or not isinstance(n.op, ast.Mod):
                continue
            if not (isinstance(n.left, ast.Constant) and isinstance(n.left.value, str)):
                continue
            body = n.left.value
            if "\n" in body and body.count("%") > 40:      # 长文档串跳过
                continue
            specs = [m for m in PCT.finditer(body) if m.group(1) != "%"]
            if not specs:
                continue
            # `%-*s` / `%.*f` 里的 `*` 各吃一个实参（首版漏了这个，把 shared_check.py:141 误报成 4 vs 5）
            stars = sum(m.group(0).count("*") for m in specs)
            if any(m.group(0).startswith("%(") for m in specs):
                continue                                   # 映射式，不算
            right = n.right
            if isinstance(right, ast.Tuple):
                got = len(right.elts)
                if any(isinstance(e, (ast.Starred,)) for e in right.elts):
                    continue                                   # *args 展开，数量不可静态判
            elif isinstance(right, ast.Constant):
                got = 1
            else:
                continue                                       # 变量/调用/属性：数量未知，不猜（首版 60 条里大半是这个假阳性）
            if got != len(specs) + stars:
                hits.append((p, n.lineno, f"{len(specs)} 个占位符 vs {got} 个实参"))
    return hits


def dup_def(root: Path):
    hits = []
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for scope in [tree] + [x for x in ast.walk(tree) if isinstance(x, ast.ClassDef)]:
            seen = {}
            for st in getattr(scope, "body", []):
                if isinstance(st, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if st.name in seen:
                        hits.append((p, st.lineno, f"{st.name}() 重定义（前一个在第 {seen[st.name]} 行）"))
                    seen[st.name] = st.lineno
    return hits


def unreach(root: Path):
    hits = []
    STOP = (ast.Return, ast.Raise, ast.Continue, ast.Break)
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for node in ast.walk(tree):
            body = getattr(node, "body", None)
            if not isinstance(body, list):
                continue
            for i, st in enumerate(body[:-1]):
                if isinstance(st, STOP):
                    nxt = body[i + 1]
                    # docstring 式的字符串表达式不算
                    if isinstance(nxt, ast.Expr) and isinstance(nxt.value, ast.Constant):
                        continue
                    hits.append((p, nxt.lineno, f"{type(st).__name__} 之后还有代码"))
                    break
    return hits


def join_abs(root: Path):
    hits = []
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == "join" and isinstance(n.func.value, ast.Attribute)
                    and n.func.value.attr == "path"):
                continue
            if len(n.args) < 2:
                continue
            for a in n.args[1:]:
                if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith("/"):
                    hits.append((p, n.lineno, f"第二参是绝对路径 {a.value!r}，前缀会被丢弃"))
                elif isinstance(a, ast.JoinedStr) and a.values and isinstance(a.values[0], ast.Constant) \
                        and isinstance(a.values[0].value, str) and a.values[0].value.startswith("/"):
                    hits.append((p, n.lineno, "第二参是绝对路径 f-string（前缀会被丢弃）"))
    return hits


def ret_finally(root: Path):
    hits = []
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Try) and n.finalbody:
                for st in n.finalbody:
                    if isinstance(st, (ast.Return, ast.Break, ast.Continue)):
                        hits.append((p, st.lineno, "finally 里 return/break/continue 会吞异常"))
    return hits


def bare_raise(root: Path):
    hits = []
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for fn in [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
            inside = set()
            for h in [x for x in ast.walk(fn) if isinstance(x, ast.ExceptHandler)]:
                for sub in ast.walk(h):
                    inside.add(id(sub))
            for n in ast.walk(fn):
                if isinstance(n, ast.Raise) and n.exc is None and id(n) not in inside:
                    hits.append((p, n.lineno, "裸 raise 不在 except 里 → RuntimeError"))
    return hits


PROBES = {
    "fmt-arity": (fmt_arity, "占位符与实参数量不符（跑到就 TypeError）"),
    "dup-def": (dup_def, "同作用域重名 def（后者静默覆盖前者）"),
    "unreach": (unreach, "return/raise 之后还有代码"),
    "join-abs": (join_abs, "os.path.join 第二参为绝对路径（前缀丢失）"),
    "ret-finally": (ret_finally, "finally 里 return/break（吞异常）"),
    "bare-raise": (bare_raise, "except 外的裸 raise"),
}


# ─────────────────────────────────── 第五轮：数值/容器域的四类（2026-12-12 追加）
def float_eq(root: Path):
    """`x == 0.0` / `abs(...) == 0.0`：浮点相等。管线的读数都是 mm/百分比，等值比较基本必错。"""
    hits = []
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for n in ast.walk(tree):
            if not isinstance(n, ast.Compare):
                continue
            for op, cmp_ in zip(n.ops, n.comparators):
                if not isinstance(op, (ast.Eq, ast.NotEq, ast.NotEq)):
                    continue
                if isinstance(cmp_, ast.Constant) and isinstance(cmp_.value, float):
                    hits.append((p, n.lineno, f"与浮点常量 {cmp_.value!r} 做 ==/!= 比较"))
    return hits


def dict_mut_iter(root: Path):
    """`for k in d: d.pop(k)` / `d[k] = …` —— 边遍历边改容器。"""
    hits = []
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for loop in [x for x in ast.walk(tree) if isinstance(x, (ast.For, ast.AsyncFor))]:
            it = loop.iter
            base = None
            if isinstance(it, ast.Name):
                base = it.id
            elif isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute) and it.func.attr in ("keys", "items", "values") \
                    and isinstance(it.func.value, ast.Name):
                base = it.func.value.id
            if base is None:
                continue
            for sub in ast.walk(loop):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) \
                        and isinstance(sub.func.value, ast.Name) and sub.func.value.id == base \
                        and sub.func.attr in ("pop", "popitem", "clear"):
                    hits.append((p, sub.lineno, f"遍历 {base} 时调用 {base}.{sub.func.attr}()"))
                    break
                # 注意：`for k in d: d[k] = v` 只换值不动键，**不改大小**，Python 允许——
                # 首版把它也报了（6 条全是这种假阳性：breadth_ab / param_sweep 的平滑迭代）。只留增删。
                if isinstance(sub, ast.Delete) and any(
                        isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name) and t.value.id == base
                        for t in sub.targets):
                    hits.append((p, sub.lineno, f"遍历 {base} 时 del {base}[…]"))
                    break
    return hits


def max_empty(root: Path):
    """`max(xs)` / `min(xs)` 不带 default 且实参不是字面量：空序列直接 ValueError。"""
    hits = []
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in ("max", "min")):
                continue
            if len(n.args) != 1 or any(k.arg == "default" for k in n.keywords):
                continue
            a = n.args[0]
            if isinstance(a, (ast.List, ast.Tuple, ast.Set)) or isinstance(a, ast.Constant):
                continue
            hits.append((p, n.lineno, f"{n.func.id}({ast.unparse(a)}) 空序列会 ValueError"))
    return hits


def except_pass(root: Path):
    """`except X: pass`（任何异常类型）——失败被吞成静默继续。"""
    hits = []
    for p in iter_py(root):
        src, tree = _parse(p)
        if tree is None:
            continue
        for h in [x for x in ast.walk(tree) if isinstance(x, ast.ExceptHandler)]:
            if len(h.body) == 1 and isinstance(h.body[0], ast.Pass):
                hits.append((p, h.lineno, f"except {ast.unparse(h.type) if h.type else ':'}: pass"))
    return hits


PROBES.update({
    "float-eq": (float_eq, "与浮点常量做等值比较"),
    "dict-mut-iter": (dict_mut_iter, "遍历中改容器"),
    "max-empty": (max_empty, "max/min 空序列无 default"),
    "except-pass": (except_pass, "except …: pass 吞失败"),
})


def scan(root: Path) -> dict:
    out = {}
    for name, (fn, desc) in PROBES.items():
        try:
            out[name] = fn(root)
        except Exception as e:      # 探针自身不许炸
            out[name] = []
            print(f"[warn] {name} 失败：{e}", file=sys.stderr)
    return out


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    root = Path(a[0]) if a else Path(".")
    top = int(a[a.index("--top") + 1]) if "--top" in a else 5
    res = scan(root)
    npy = sum(1 for _ in iter_py(root))
    print(f"[probe-syntax] {root}  {npy} 个 .py")
    for name, (fn, desc) in PROBES.items():
        hits = res[name]
        rel = {}
        for p, ln, why in hits:
            try:
                rel.setdefault(p.relative_to(root).as_posix(), []).append((ln, why))
            except ValueError:
                rel.setdefault(p.name, []).append((ln, why))
        print(f"  {name:12s} {len(hits):5d} 处 / {len(rel):4d} 文件  — {desc}")
        for i, (f, lst) in enumerate(sorted(rel.items())):
            if i >= top:
                break
            print(f"      {f}:{lst[0][0]}  {lst[0][1]}" + (f"  (+{len(lst)-1})" if len(lst) > 1 else ""))


if __name__ == "__main__":
    main()
