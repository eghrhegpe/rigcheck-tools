# -*- coding: utf-8 -*-
"""samename_scan.py — 同名函数「分叉」扫描（只读）。

为什么需要它：dupfunc_scan 只抓逐字相同的副本，抓不到更危险的一类——**同名、体近似、
但其中一份改过另一份没改**。uv_overlap / glb_uv_overlap_peek 的 overlap_area 就是这样：
12 个函数逐字同，唯独它有 8 行差异，共享版反而是没修复的那个。

判据（对每个函数名）：
  体哈希相同                → SAME    (归 dupfunc_scan 管，这里不重复报)
  体哈希不同、相似度 ≥ 阈值  → SPLIT   疑似分叉：一份改过、另一份没跟上
  体哈希不同、相似度 < 阈值  → DISTINCT 正常重名（如各自 main）

相似度用 difflib.SequenceMatcher 在归一化体上算，取该名字下最接近的一对。
修复线索：体里出现 R38-F / §二十 / 病根 / 修 等字样的版本标记 FIXED_HINT。

用法：
  python3 samename_scan.py --json out.json
  python3 samename_scan.py --min-sim 0.7 --only-split
"""
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse
import ast
import copy
import difflib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = TOOL_REPO_ROOT
from proc_io import write_json  # noqa: E402
from paths_hash import text_digest  # noqa: E402  摘要唯一实现
SKIP = {"__pycache__", ".git", "reports", "archive", "papers", "docs"}
ENTRY = {"main", "parse_argv", "parse_args", "parse_opt", "argparse", "__init__", "opt", "arg"}
FIX_RE = re.compile(r"R\d+-F\d+|§[一二三四五六七八九十]+\.\d+|病根|修复|修过|已修")


class _Rename(ast.NodeTransformer):
    """把局部变量与形参统一成 v0/v1…（按首次出现），用来判「只改了名字」。"""

    def __init__(self):
        self.map = {}

    def _name(self, n):
        if n not in self.map:
            self.map[n] = "v%d" % len(self.map)
        return self.map[n]

    def visit_arg(self, node):
        node.arg = self._name(node.arg)
        node.annotation = None
        return node

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Store):
            node.id = self._name(node.id)
        elif isinstance(node.ctx, ast.Load) and node.id in self.map:
            node.id = self.map[node.id]
        return node


def sem_body(fn):
    """语义化函数体：去 docstring、去注解、局部名归一，再 unparse。"""
    fn2 = copy.deepcopy(fn)
    fn2.returns = None
    b = fn2.body
    if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) \
            and isinstance(b[0].value.value, str):
        b = b[1:]
    mod = ast.Module(body=b, type_ignores=[])
    r = _Rename()
    r.visit(fn2.args)   # 形参不在 body 里，须先注册，否则 body 里的参数名不会被归一
    mod = r.visit(mod)
    return "\n".join(ast.unparse(n) for n in mod.body if ast.unparse(n).strip())


def body_of(fn):
    b = fn.body
    if b and isinstance(b[0], ast.Expr) and isinstance(b[0].value, ast.Constant) \
            and isinstance(b[0].value.value, str):
        b = b[1:]
    return "\n".join(ast.unparse(n) for n in b if ast.unparse(n).strip())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--min-sim", type=float, default=0.70)
    ap.add_argument("--only-split", action="store_true")
    a = ap.parse_args()

    by_name = defaultdict(list)     # name -> [(file, body, hash)]
    for p in sorted(HERE.rglob("*.py")):
        rel = p.relative_to(HERE)
        if any(part in SKIP for part in rel.parts):
            continue
        try:
            t = ast.parse(p.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            continue
        for n in t.body:
            if isinstance(n, ast.FunctionDef):
                b = body_of(n)
                if len(b.splitlines()) < 3:
                    continue
                by_name[n.name].append((str(rel), b, text_digest(b, "sha1", short=12),
                                        text_digest(sem_body(n), "sha1", short=12)))

    rows = []
    for name, items in by_name.items():
        hashes = {x[2] for x in items}
        semhashes = {x[3] for x in items}
        if len(semhashes) == 1 and len(items) > 1:
            # 语义归一后只剩一种体：纯改名 / 去注解 / 去 docstring
            rows.append(dict(func=name, n=len(items), variants=len(hashes), sim=1.0, changed=0,
                             status="RENAME_ONLY", kind="RENAME_ONLY",
                             a=items[0][0], b=items[-1][0],
                             a_fixed=False, b_fixed=False,
                             a_lines=len(items[0][1].splitlines()),
                             b_lines=len(items[-1][1].splitlines())))
            continue
        if len(items) < 2 or len(hashes) < 2:
            continue
        # 先按体哈希去重、最多留 10 个变体，再两两比
        uniq = {}
        for it in items:
            uniq.setdefault(it[3], it)
        cand = list(uniq.values())[:10]
        if len(cand) < 2:
            continue
        # 行集合 Jaccard 快速预筛，避免 SequenceMatcher 在大函数上爆炸
        sets = [set(x[1].splitlines()) for x in cand]
        best = (0.0, None, None)
        for i in range(len(cand)):
            for j in range(i + 1, len(cand)):
                inter = len(sets[i] & sets[j])
                union = len(sets[i] | sets[j]) or 1
                jac = inter / union
                if jac < 0.35:
                    continue
                r = difflib.SequenceMatcher(None, cand[i][1], cand[j][1]).ratio()
                if r > best[0]:
                    best = (r, cand[i], cand[j])
        if best[1] is None:
            continue
        sim, A, B = best
        # 变了几行、是逻辑差异还是只剩参数名/docstring
        sm = difflib.SequenceMatcher(None, A[1], B[1])
        changed = sum(max(i2 - i1, j2 - j1)
                      for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != "equal")
        rows.append(dict(func=name, n=len(items), variants=len(hashes),
                         sim=round(sim, 3),
                         status=("ENTRY" if name in ENTRY else ("SPLIT" if sim >= a.min_sim else "DISTINCT")),
                         changed=changed,
                         kind=("ENTRY" if name in ENTRY else ("COSMETIC" if changed <= 3 else "LOGIC")),
                         a=A[0], b=B[0],
                         a_fixed=bool(FIX_RE.search(A[1])), b_fixed=bool(FIX_RE.search(B[1])),
                         a_lines=len(A[1].splitlines()), b_lines=len(B[1].splitlines())))

    rows.sort(key=lambda r: (r["status"] != "SPLIT", -r["sim"]))
    split = [r for r in rows if r["status"] == "SPLIT"]
    rename = [r for r in rows if r["status"] == "RENAME_ONLY"]
    entry = [r for r in rows if r["status"] == "ENTRY"]
    logic = [r for r in split if r["kind"] == "LOGIC"]
    print(f"SAMENAME names={len(rows)} entry={len(entry)} split={len(split)} "
          f"distinct={len(rows)-len(split)-len(entry)} "
          f"| split_logic={len(logic)} split_cosmetic={len(split)-len(logic)} rename_only={len(rename)}")
    show = split if a.only_split else rows
    for r in show[:30]:
        flag = ""
        if r["a_fixed"] != r["b_fixed"]:
            flag = "  <-- 只有%s带修复线索" % ("a" if r["a_fixed"] else "b")
        print(f"  {r['status']:<8s} {r['kind']:<8s} {r['func']:<26s} n={r['n']} variants={r['variants']} sim={r['sim']:.2f} chg={r['changed']}"
              f"  {r['a']}({r['a_lines']}L) vs {r['b']}({r['b_lines']}L){flag}")
    if a.json:
        write_json(a.json, rows, indent=1)
        print("written", a.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
