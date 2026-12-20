# -*- coding: utf-8 -*-
"""split_plan.py — 拆分对象的只读测绘与「抽函数」草案生成器。

不自动改源码：它只回答两个机械问题，剩余命名/职责边界由人拍板。
  1) scan   哪个函数的拆分优先级高（行数/分支/嵌套/风险形态）
  2) extract 指定顶层语句区间搬成 helper 时需要哪些入参、返回哪些变量、有哪些控制流风险

用法：
    python3 infrastructure/inventory/split_plan.py scan bind/bind_gate.py --min-lines 80
    python3 infrastructure/inventory/split_plan.py extract bind/bind_gate.py main 720 779
    python3 infrastructure/inventory/split_plan.py scan bind/bind_gate.py --json /tmp/plan.json

边界：
  - 只读 AST/源码，不执行目标模块，不落盘改写；
  - live-in 采用保守口径（块内读到的外层局部名全部列入参），宁可多一个参数也不漏；
  - 块内含 return/break/continue/yield/await 只标 risk，不假装能机械搬走。
"""
from __future__ import annotations

import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
import argparse
import ast
import sys
import textwrap
from pathlib import Path

from proc_io import write_json  # noqa: E402  （path bootstrap 之后）

SCHEMA_SCAN = "split-plan-scan/v1"
SCHEMA_EXTRACT = "split-plan-extract/v1"
SKIP_DIRS = {".git", "__pycache__", ".work", "node_modules", "archive", "legacy",
             "fixtures", "testdata", "reports"}
FUNC_NODES = (ast.FunctionDef, ast.AsyncFunctionDef)


def _depth(node, base=0):
    best = base
    for child in ast.iter_child_nodes(node):
        if isinstance(child, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.With,
                              ast.AsyncWith, ast.Try)):
            best = max(best, _depth(child, base + 1))
        else:
            best = max(best, _depth(child, base))
    return best


def _branches(node):
    return sum(1 for n in ast.walk(node)
               if isinstance(n, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.Try,
                                 ast.BoolOp, ast.IfExp)))


def _arg_count(node):
    a = node.args
    return len(a.posonlyargs) + len(a.args) + len(a.kwonlyargs)


def _own_nodes(node):
    """遍历函数自身节点，不下钻嵌套函数/类（否则 return 计数会把闭包算进来）。"""
    stack = list(node.body)
    while stack:
        cur = stack.pop()
        yield cur
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        stack.extend(ast.iter_child_nodes(cur))


def _scan_record(node, rel, src_lines):
    end = node.end_lineno or node.lineno
    own = list(_own_nodes(node))
    nested = sum(1 for n in ast.walk(node)
                 if n is not node and isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)))
    returns = sum(1 for n in own if isinstance(n, ast.Return))
    risks = []
    if returns > 2:
        risks.append("many_returns")
    if nested:
        risks.append("nested_defs")
    if any(isinstance(n, ast.Try) and n.finalbody for n in own):
        risks.append("try_finally")
    if any(isinstance(n, (ast.Global, ast.Nonlocal)) for n in ast.walk(node)):
        risks.append("global_nonlocal")
    if any(isinstance(n, (ast.Yield, ast.YieldFrom, ast.Await)) for n in own):
        risks.append("yield_await")
    if any(isinstance(n, (ast.Break, ast.Continue)) for n in own):
        risks.append("break_continue")
    length = end - node.lineno + 1
    branch = _branches(node)
    return {
        "file": rel,
        "function": node.name,
        "line": node.lineno,
        "end_line": end,
        "length": length,
        "args": _arg_count(node),
        "depth": _depth(node),
        "branches": branch,
        "returns": returns,
        "nested_defs": nested,
        "risks": risks,
        "score": length + 2 * branch + 20 * min(nested, 3),
    }


def _expand_paths(paths):
    out = []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for q in sorted(p.rglob("*.py")):
                if q.name == "__init__.py":
                    continue
                if any(part in SKIP_DIRS or part.startswith(".") for part in q.parts):
                    continue
                out.append(q)
        else:
            out.append(p)
    return out


def scan(paths, min_lines=80):
    rows, errors, files = [], [], []
    for p in _expand_paths(paths):
        rel = p.as_posix()
        if not p.is_file():
            errors.append({"file": rel, "error": "missing"})
            continue
        try:
            src = p.read_text(encoding="utf-8", errors="replace")
            tree = ast.parse(src)
        except SyntaxError as exc:
            errors.append({"file": rel, "error": "syntax: %s" % exc})
            continue
        files.append(rel)
        lines = src.splitlines()
        for node in ast.walk(tree):
            if isinstance(node, FUNC_NODES):
                rec = _scan_record(node, rel, lines)
                if rec["length"] >= min_lines:
                    rows.append(rec)
    rows.sort(key=lambda r: (-r["score"], -r["length"], r["file"], r["line"]))
    return {
        "schema": SCHEMA_SCAN,
        "min_lines": min_lines,
        "files": files,
        "errors": errors,
        "count": len(rows),
        "candidates": rows,
    }


def _bound_names(stmts):
    """本作用域内绑定的局部名（不进入嵌套函数/类体）。"""
    names = set()
    stack = list(stmts)
    while stack:
        n = stack.pop()
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(n.name)
            continue
        if isinstance(n, ast.Lambda):
            continue
        if isinstance(n, ast.Name) and isinstance(n.ctx, (ast.Store, ast.Del)):
            names.add(n.id)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            for alias in n.names:
                names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(n, ast.ExceptHandler) and n.name:
            names.add(n.name)
        elif isinstance(n, ast.arg):
            names.add(n.arg)
        stack.extend(ast.iter_child_nodes(n))
    return names


def _loaded_names(stmts):
    """块内读取到的名字（保守含闭包体里的读取及 += 的读改写）。"""
    out = set()
    for stmt in stmts:
        for n in ast.walk(stmt):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                out.add(n.id)
            elif isinstance(n, ast.AugAssign):
                for t in ast.walk(n.target):
                    if isinstance(t, ast.Name):
                        out.add(t.id)
    return out


def _params(node):
    a = node.args
    names = [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]
    if a.vararg:
        names.append(a.vararg.arg)
    if a.kwarg:
        names.append(a.kwarg.arg)
    return names


def _find_function(tree, name, start, end):
    hits = [n for n in ast.walk(tree) if isinstance(n, FUNC_NODES) and n.name == name]
    if not hits:
        raise ValueError("找不到函数：%s" % name)
    covering = [n for n in hits if n.lineno <= start and (n.end_lineno or n.lineno) >= end]
    if covering:
        return max(covering, key=lambda n: n.lineno)
    if len(hits) == 1:
        return hits[0]
    return min(hits, key=lambda n: abs(n.lineno - start))


def extract(path, func_name, start, end, helper_name=None):
    p = Path(path)
    src = p.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(src)
    except SyntaxError as exc:
        raise ValueError("源码语法错误：%s" % exc) from exc
    fn = _find_function(tree, func_name, start, end)
    body = list(fn.body)
    if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
            and isinstance(body[0].value.value, str):
        body = body[1:]
    picked = [(i, n) for i, n in enumerate(body)
              if n.lineno >= start and (n.end_lineno or n.lineno) <= end]
    if not picked:
        spans = ["%s-%s" % (n.lineno, n.end_lineno or n.lineno) for n in body]
        raise ValueError("区间 %s-%s 内没有顶层语句（可选：%s）"
                         % (start, end, ", ".join(spans[:20])))
    idxs = {i for i, _ in picked}
    block = [n for _, n in picked]
    first = min(n.lineno for n in block)
    last = max(n.end_lineno or n.lineno for n in block)
    full_lines = src.splitlines()
    block_src = textwrap.dedent("\n".join(full_lines[first - 1:last]))

    before = [n for i, n in enumerate(body) if i < min(idxs)]
    params = _params(fn)
    outer_bound = set(params) | _bound_names(before)
    block_bound = _bound_names(block)
    block_loaded = _loaded_names(block)
    after_idx = max(idxs) + 1
    loaded_after = _loaded_names(body[after_idx:])

    # 保守口径：块内读到的外层局部名都列入参；块内绑定且块后被读的名字都返回。
    live_in = sorted(n for n in block_loaded if n in outer_bound)
    live_out = sorted(n for n in block_bound if n in loaded_after)

    risks = []
    if any(isinstance(n, ast.Return) for stmt in block for n in ast.walk(stmt)):
        risks.append("return_in_block")
    if any(isinstance(n, (ast.Yield, ast.YieldFrom, ast.Await)) for stmt in block
           for n in ast.walk(stmt)):
        risks.append("yield_await")
    if any(isinstance(n, (ast.Break, ast.Continue)) for stmt in block for n in ast.walk(stmt)):
        risks.append("break_continue")
    if any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda))
           for stmt in block for n in ast.walk(stmt)):
        risks.append("nested_defs")
    if any(isinstance(n, (ast.Global, ast.Nonlocal)) for stmt in block
           for n in ast.walk(stmt)):
        risks.append("global_nonlocal")
    if any(isinstance(n, ast.Try) and n.finalbody for stmt in block for n in ast.walk(stmt)):
        risks.append("try_finally")
    # 块内有 return 的语句若被抽出，原控制流会变；阻塞性风险单独标明。
    blocking = [r for r in risks if r in ("return_in_block", "yield_await", "break_continue",
                                          "global_nonlocal")]

    hname = helper_name or ("_%s_step" % func_name.lstrip("_"))
    sig = "%s(%s)" % (hname, ", ".join(live_in))
    ret = ""
    if live_out:
        ret = "\n    return " + (live_out[0] if len(live_out) == 1 else "(%s)" % ", ".join(live_out))
    indented = "\n".join("    " + line if line else "" for line in block_src.splitlines())
    proposal = "def %s:\n%s%s\n" % (sig, indented, ret)
    if live_out:
        call = "%s = %s(%s)" % (", ".join(live_out), hname, ", ".join(live_in))
    elif live_in:
        call = "%s(%s)" % (hname, ", ".join(live_in))
    else:
        call = "%s()" % hname

    return {
        "schema": SCHEMA_EXTRACT,
        "file": p.as_posix(),
        "function": func_name,
        "function_line": fn.lineno,
        "span": [first, last],
        "statements": len(block),
        "params": live_in,
        "returns": live_out,
        "risks": risks,
        "blocking_risks": blocking,
        "source": block_src,
        "helper_name": hname,
        "proposal": proposal,
        "call": call,
    }


def _print_scan(res):
    print("SPLIT-PLAN scan %d 文件 | 候选 %d（min_lines=%d）"
          % (len(res["files"]), res["count"], res["min_lines"]))
    if res["errors"]:
        print("errors:", "; ".join("%s:%s" % (e["file"], e["error"]) for e in res["errors"][:5]))
    for r in res["candidates"][:15]:
        risk = ("  risks=" + ",".join(r["risks"])) if r["risks"] else ""
        print("%5d行 %-28s %s:%d-%d args=%d depth=%d branch=%d ret=%d%s"
              % (r["length"], r["function"], r["file"], r["line"], r["end_line"],
                 r["args"], r["depth"], r["branches"], r["returns"], risk))


def _print_extract(res):
    print("SPLIT-PLAN extract %s::%s [%d-%d] %d 语句"
          % (res["file"], res["function"], res["span"][0], res["span"][1], res["statements"]))
    print("params:", ", ".join(res["params"]) or "-")
    print("returns:", ", ".join(res["returns"]) or "-")
    print("risks:", ", ".join(res["risks"]) or "-")
    if res["blocking_risks"]:
        print("BLOCKING:", ", ".join(res["blocking_risks"]))
    print("\n--- proposal ---\n" + res["proposal"])
    print("call:", res["call"])


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="拆分对象测绘与抽函数草案（只读）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sp = sub.add_parser("scan", help="扫描长函数候选")
    sp.add_argument("paths", nargs="+")
    sp.add_argument("--min-lines", type=int, default=80)
    sp.add_argument("--json", metavar="PATH")
    ep = sub.add_parser("extract", help="给一段顶层语句生成抽函数草案")
    ep.add_argument("file")
    ep.add_argument("function")
    ep.add_argument("start", type=int)
    ep.add_argument("end", type=int)
    ep.add_argument("--name", default="")
    ep.add_argument("--json", metavar="PATH")
    a = ap.parse_args(argv)
    try:
        res = (scan(a.paths, a.min_lines) if a.cmd == "scan"
               else extract(a.file, a.function, a.start, a.end, a.name or None))
    except (OSError, ValueError) as exc:
        print("SPLIT-PLAN error: %s" % exc, file=sys.stderr)
        return 2
    (_print_scan(res) if a.cmd == "scan" else _print_extract(res))
    if a.json:
        write_json(Path(a.json), res, indent=1)
        print("→ " + a.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())