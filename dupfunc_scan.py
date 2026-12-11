# -*- coding: utf-8 -*-
"""dupfunc_scan.py — 函数体级重复实现扫描（只读）。

口径：同名函数 + 归一化函数体（去注释、去空行、去缩进差异）哈希相同 → 同一副本组。
与 script_unify 的旧报告不同，这里每次现算，不吃过期快照。

判读辅助：若 core/ 或 riglib.py 里已有同名函数，则该组标 HOISTED（已有归宿）。

用法：
  python3 dupfunc_scan.py                # 只报 n>=2 的组
  python3 dupfunc_scan.py --json out.json
  python3 dupfunc_scan.py --min 3        # 只看 3 份以上
  python3 dupfunc_scan.py --nested       # 连定义在别的函数体里的也算（默认只看模块顶层）

为什么要有 --nested：顶层 `t.body` 看得见的是「各脚本各抄一份」，看不见的是
**嵌在别的函数里**的那类。core/topo.components() 内联的 find/union 就是这么漏的 ——
dupfunc 当时报 3 份并查集，实际 45 处。
嵌套模式的站点记成 `文件::外层.内层`，便于判断它属于谁的作用域。
（此能力原在独立脚本 nested_dup_scan.py，2026-12-11 并入本工具：两个扫描器
本身就是一份重复，且独立件未登记 TOOLS 会被归档。）
"""
import argparse
import ast
import hashlib
import json
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKIP = {"__pycache__", ".git", "reports", "archive", "papers", "docs"}


def norm_body(fn: ast.FunctionDef) -> str:
    """归一化函数体：去 docstring、去空行、去首尾缩进。"""
    body = fn.body
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    txt = "\n".join(ast.unparse(n) for n in body if ast.unparse(n).strip())
    return txt


def walk_with_path(node, prefix=""):
    """递归收 FunctionDef，同时记住外层路径（`外层.内层`）。"""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.FunctionDef):
            path = f"{prefix}.{child.name}" if prefix else child.name
            yield child, path
            yield from walk_with_path(child, path)
        else:
            yield from walk_with_path(child, prefix)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--min", type=int, default=2)
    ap.add_argument("--nested", action="store_true",
                    help="连嵌套函数一起收（站点记 文件::外层.内层）")
    a = ap.parse_args()

    groups = defaultdict(list)
    bad = 0
    from rigcheck_util import iter_files
    for p, _ in iter_files(HERE):
        rel = p.relative_to(HERE)
        if any(part in SKIP for part in rel.parts):
            continue
        try:
            t = ast.parse(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            bad += 1
            continue
        if a.nested:
            for fn, path in walk_with_path(t):
                b = norm_body(fn)
                if len(b.splitlines()) < 2:
                    continue
                h = hashlib.sha1(b.encode()).hexdigest()[:12]
                groups[(path, h)].append(f"{rel}::{path}")
        else:
            for n in t.body:
                if isinstance(n, ast.FunctionDef):
                    b = norm_body(n)
                    if len(b.splitlines()) < 2:      # 一行工具不收
                        continue
                    h = hashlib.sha1(b.encode()).hexdigest()[:12]
                    groups[(n.name, h)].append(str(rel))

    hoisted = set()
    for src in ("core", "riglib.py"):
        q = HERE / src
        if q.is_file():
            try:
                t = ast.parse(q.read_text(encoding="utf-8"))
                hoisted |= {n.name for n in ast.walk(t) if isinstance(n, ast.FunctionDef)}
            except (SyntaxError, UnicodeDecodeError, ValueError):
                pass
        elif q.is_dir():
            for f in q.glob("*.py"):
                try:
                    t = ast.parse(f.read_text(encoding="utf-8"))
                    hoisted |= {n.name for n in ast.walk(t) if isinstance(n, ast.FunctionDef)}
                except (SyntaxError, UnicodeDecodeError, ValueError):
                    pass

    rows = []
    for (name, h), files in groups.items():
        if len(files) < a.min:
            continue
        short = name.rsplit(".", 1)[-1] if a.nested else name
        rows.append(dict(func=name, n=len(files), hash=h, files=files,
                         status="HOISTED" if short in hoisted else "OPEN"))
    rows.sort(key=lambda r: (-r["n"], r["func"]))

    open_n = sum(1 for r in rows if r["status"] == "OPEN")
    print(f"DUPFUNC groups={len(rows)} open={open_n} hoisted={len(rows)-open_n} parse_fail={bad}")
    for r in rows[:25]:
        tag = r["status"]
        print(f"  {tag:<8s} {r['func']:<34s} n={r['n']}  {', '.join(r['files'][:4])}")

    if a.json:
        Path(a.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1))
        print("written", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
