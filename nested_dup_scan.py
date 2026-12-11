# -*- coding: utf-8 -*-
"""nested_dup_scan.py — 含嵌套函数的重复实现扫描（只读）。

`dupfunc_scan` 只走模块顶层 `t.body`，看得见的是「各脚本各抄一份」；
看不见的是**定义在别的函数体里**的那类。`core/topo.components()` 内联的
find/union 就是这么漏掉的：dupfunc 报 3 份并查集，实际 5 份。

本扫描用 `ast.walk` 收全部 FunctionDef，按「名字 + 归一化体」分组，
每条站点记成 `文件::外层.内层` 这样的路径，便于判断它到底属于谁的作用域。

用法：
  python3 nested_dup_scan.py              # 只报 n>=2
  python3 nested_dup_scan.py --nested-only  # 只看至少一侧是嵌套的组
  python3 nested_dup_scan.py --json out.json
"""
import argparse
import ast
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from dupfunc_scan import SKIP, norm_body

HERE = Path(__file__).resolve().parent


def walk_funcs(tree):
    """→ [(路径, 名字, 归一化体, 是否嵌套)]，路径形如 `outer.inner`。"""
    out = []

    def rec(node, prefix):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, ast.FunctionDef):
                path = f"{prefix}.{ch.name}" if prefix else ch.name
                out.append((path, ch.name, norm_body(ch), bool(prefix)))
                rec(ch, path)
            elif isinstance(ch, (ast.If, ast.For, ast.While, ast.Try, ast.With)):
                rec(ch, prefix)

    rec(tree, "")
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--min", type=int, default=2)
    ap.add_argument("--nested-only", action="store_true")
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
        for path, name, body, nested in walk_funcs(t):
            if len(body.splitlines()) < 2:
                continue
            groups[(name, hashlib.sha1(body.encode()).hexdigest()[:12])].append(
                {"file": str(rel), "path": path, "nested": nested})

    rows = []
    for (name, h), sites in groups.items():
        if len(sites) < a.min:
            continue
        if a.nested_only and not any(s["nested"] for s in sites):
            continue
        rows.append({"func": name, "n": len(sites), "hash": h, "sites": sites})
    rows.sort(key=lambda r: -r["n"])

    if a.json:
        Path(a.json).write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in rows:
        tag = "NESTED" if any(s["nested"] for s in r["sites"]) else "TOP   "
        names = ",".join(s["path"] for s in r["sites"][:3])
        print(f"{tag} {r['func']:16} n={r['n']:2}  {names}{'…' if r['n']>3 else ''}")
    print(f"NESTEDDUP groups={len(rows)} parse_fail={bad}")


if __name__ == "__main__":
    main()
