# -*- coding: utf-8 -*-
"""importability_audit.py — 全仓脚本「可 import 性」只读审计。

为什么先做这个：单一事实源的前提是脚本能被 import。裸 main() 在顶层的脚本
import 即执行，既不能复用也不能被别的工具当库调。本工具只读，不改任何文件。

分类（AST 判定，不执行代码）：
  GUARDED   已有 if __name__ == "__main__"
  BARE_MAIN 顶层最后是裸 main()（或 main 的别名调用）——可机械加守卫
  RUNNER     顶层有真实副作用（open_mainfile / mode_set / gltf 等）——运行型脚本，
             不追求可 import；sys.path.insert 与顶层 print 已从判据剔除
  LIBRARY   顶层无调用，纯库
  NOMAIN     定义了 main 但从不调用
  argv_at_import 顶层就取 sys.argv（import 即 IndexError），独立标记，不并入 GUARDED

用法：
  python3 importability_audit.py                # 表格 + json
  python3 importability_audit.py --json out.json
  python3 importability_audit.py --class BARE_MAIN --list
"""
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse
import ast
import json
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
sys.path.insert(0, str(HERE))
from proc_io import write_json  # noqa: E402
SKIP_DIRS = {"core", "__pycache__", ".git", "reports", "docs"}


def classify(path: Path):
    try:
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
    except Exception as e:
        return dict(cls="PARSE_ERROR", detail=f"{type(e).__name__}: {e}", calls=[])
    has_guard = False
    has_main_def = False
    argv_at_import = False
    bare = []
    for node in tree.body:
        if isinstance(node, ast.If):
            t = node.test
            if (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name)
                    and t.left.id == "__name__"):
                has_guard = True
        elif isinstance(node, ast.FunctionDef):
            if node.name == "main":
                has_main_def = True
        elif (isinstance(node, (ast.Assign, ast.AnnAssign)) and "sys.argv" in ast.unparse(node)
              and not isinstance(getattr(node, "value", None), ast.Constant)):
            u = ast.unparse(node)
            # 有 `if "--" in sys.argv else` 兜底的属安全写法，不算危险
            guarded = ("in sys.argv" in u and " else " in u)   # `... if "--" in sys.argv else []`
            if not guarded:
                argv_at_import = True     # 顶层裸取 argv：import 即 IndexError
        elif isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            fn = node.value.func
            name = getattr(fn, "id", None) or getattr(fn, "attr", None) or "?"
            q = ast.unparse(fn)
            if name == "insert" and q.startswith("sys.path.insert"):
                continue            # 纯导路，非副作用
            bare.append(dict(name=name, qualified=q, line=node.lineno))
    # 假阳性剔除：sys.path.insert / 顶层 print 不是流程副作用
    bare = [b for b in bare if b["name"] not in ("print", "insert", "pop", "append", "add")
            or b.get("qualified") not in ("sys.path.insert",)]
    if has_guard:
        cls = "GUARDED"
    elif any(b["name"] == "main" for b in bare):
        cls = "BARE_MAIN"
    elif bare:
        cls = "RUNNER"
    elif has_main_def:
        cls = "NOMAIN"          # 定义了 main 但从不调用（死代码或靠外部调）
    else:
        cls = "LIBRARY"
    return dict(cls=cls, detail="", calls=bare, argv_at_import=argv_at_import)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--class", dest="want")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    rows = []
    from rigcheck_util import iter_files
    for p, _ in iter_files(HERE):
        rel = p.relative_to(HERE)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        r = classify(p)
        r["file"] = str(rel)
        r["loc"] = len(p.read_text(encoding="utf-8").splitlines())
        rows.append(r)

    from collections import Counter
    cnt = Counter(r["cls"] for r in rows)
    print(f"IMPORTABILITY files={len(rows)} " + " ".join(f"{k}={v}" for k, v in sorted(cnt.items())))

    if a.want:
        for r in rows:
            if r["cls"] == a.want:
                extra = ",".join(f"{c['name']}@{c['line']}" for c in r["calls"][:3])
                print(f"  {r['file']:<52s} {r['loc']:>5d}L  {extra}")
    elif a.list:
        for r in rows:
            if r["cls"] in ("BARE_MAIN", "BARE_OTHER"):
                print(f"{r['cls']:<11s} {r['file']}")

    if a.json:
        write_json(a.json, rows, indent=1)
        print("written", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
