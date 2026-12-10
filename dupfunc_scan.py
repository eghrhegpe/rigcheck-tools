# -*- coding: utf-8 -*-
"""dupfunc_scan.py — 函数体级重复实现扫描（只读）。

口径：同名函数 + 归一化函数体（去注释、去空行、去缩进差异）哈希相同 → 同一副本组。
与 script_unify 的旧报告不同，这里每次现算，不吃过期快照。

判读辅助：若 core/ 或 riglib.py 里已有同名函数，则该组标 HOISTED（已有归宿）。

用法：
  python3 dupfunc_scan.py                # 只报 n>=2 的组
  python3 dupfunc_scan.py --json out.json
  python3 dupfunc_scan.py --min 3        # 只看 3 份以上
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--min", type=int, default=2)
    a = ap.parse_args()

    groups = defaultdict(list)
    bad = 0
    for p in sorted(HERE.rglob("*.py")):
        rel = p.relative_to(HERE)
        if any(part in SKIP for part in rel.parts):
            continue
        try:
            t = ast.parse(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            bad += 1
            continue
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
        rows.append(dict(func=name, n=len(files), hash=h, files=files,
                         status="HOISTED" if name in hoisted else "OPEN"))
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
