# -*- coding: utf-8 -*-
"""verdictify.py — 把 `sys.exit(X)` 换成 `raise SystemExit(emit_rc(X))`（B4 批量接末行）。

纪律（与 §19 一致）：**X 的求值不变、rc 不变、人读文本不变**，只多一行 `RESULT {json}`。
所以这不是"改判据"，是"补出口"。

做法：AST 定位那条唯一 `sys.exit(...)` 调用，按列切片替换成 `raise SystemExit(emit_rc(...))`，
再在 import 区补 `from core.verdict import emit_rc`。不动任何别的字符（行号会往下挪）。

用法：
    python3 verdictify.py --check            # 只体检，列出能不能接
    python3 verdictify.py --all              # 对所有合格文件接上
    python3 verdictify.py -- <file...>       # 指定文件
    运行后必跑: probe_verdict_batch2.py
"""
from __future__ import annotations

import argparse
import ast
import io
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
BOOT = 'sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\n'
IMPORT = "from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）\n"


def exit_calls(tree):
    out = []
    for n in ast.walk(tree):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "exit" and isinstance(n.func.value, ast.Name)
                and n.func.value.id == "sys"):
            out.append(n)
    return out


def classify(path):
    """→ (ok, reason)。合格条件：唯一 sys.exit、已 import emit_rc 或能补 import、有 bootstrap 或能补。"""
    src = io.open(path, encoding="utf-8").read()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return False, "语法错:%s" % e.msg
    calls = exit_calls(tree)
    if len(calls) != 1:
        return False, "sys.exit 出现 %d 次（要恰好 1 次，多处改不清）" % len(calls)
    if len(calls[0].args) != 1:
        return False, "sys.exit 无参数（rc 由 None 决定，接不接都一样，先不动）"
    if src.count("emit_rc(") :
        return False, "已接过"
    if IMPORT in src:
        return False, "已有 import 但没接（异常，人工看）"
    return True, ast.unparse(calls[0])[:60]


def bootstrap_ok(src):
    return ("sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))" in src
            or "__import__(\"sys\").path.insert" in src)


def convert(path):
    src = io.open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    call = exit_calls(tree)[0]
    lines = src.splitlines(keepends=True)
    ln = lines[call.lineno - 1]
    # 该行可能整句就是 sys.exit(...)；按列精确切，保留前导缩进与行尾
    pre, post = ln[: call.col_offset], ln[call.end_col_offset:]
    assert pre.strip() == "", (path, "sys.exit 前面还有别的语句：%r" % pre)
    inner = ln[call.col_offset + len("sys.exit("): call.end_col_offset - 1]
    lines[call.lineno - 1] = pre + "raise SystemExit(emit_rc(" + inner + "))" + post
    out = "".join(lines)

    # import：按 **AST** 找最后一条模块级 import（文本扫会撞上 docstring 里以 from/import 开头的行），
    # 插在它后面；没有 bootstrap 就先补 bootstrap。__future__ 必须留在最前面。
    tree2 = ast.parse(out)
    imports = [n for n in tree2.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    ls = out.splitlines(keepends=True)
    if imports:
        at = imports[-1].end_lineno
        add = [IMPORT] if bootstrap_ok(out) else [BOOT, IMPORT]
        ls[at:at] = add
    else:                                            # 一条 import 都没有：紧跟 docstring 之后
        doc = tree2.body[0] if tree2.body and isinstance(tree2.body[0], ast.Expr) else None
        at = doc.end_lineno if doc else 0
        ls[at:at] = [BOOT, IMPORT, "\n"]
    out = "".join(ls)
    io.open(path, "w", encoding="utf-8").write(out)
    return inner.strip()


def candidates(only_verdict=True):
    """仓内合格文件（按路径排序）。默认只要"自己已经印 VERDICT / PASS / FAIL"的，
    避免把 400+ 个纯 `sys.exit(main())` 的工具一次性全接上——那批要独立评审。"""
    out = []
    for dirpath, dirnames, names in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".git", "_archive", "archive", "__pycache__")]
        for nm in sorted(names):
            if not nm.endswith(".py"):
                continue
            p = os.path.join(dirpath, nm)
            ok, why = classify(p)
            if not ok:
                continue
            if only_verdict:
                src = io.open(p, encoding="utf-8", errors="replace").read()
                if not any(w in src for w in ("VERDICT", "PASS", "FAIL")):
                    continue
            out.append((os.path.relpath(p, ROOT), why))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--anyway", action="store_true", help="连不印判决词的工具一起接（默认不）")
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()

    if a.files and a.files[0] == "--":
        a.files = a.files[1:]
    todo = a.files or ([f for f, _ in candidates(only_verdict=not a.anyway)] if a.all else [])
    if a.check or not todo:
        rows = candidates(only_verdict=not a.anyway) if not a.files else [(f,) + classify(os.path.join(ROOT, f)) for f in a.files]
        print("VERDICTIFY 可接 %d 个" % len(rows))
        for r in rows:
            print("   %-36s %s" % (r[0], r[1] if len(r) > 1 else ""))
        return 0

    done = []
    for f in todo:
        p = os.path.join(ROOT, f)
        ok, why = classify(p)
        if not ok:
            print("SKIP %-36s %s" % (f, why))
            continue
        inner = convert(p)
        rc = subprocess.run([sys.executable, "-m", "py_compile", p], capture_output=True)
        if rc.returncode != 0:
            print("FAIL %-36s 编译失败，已回滚" % f)
            subprocess.run(["git", "checkout", "--", p])
            continue
        done.append((f, inner))
        print("OK   %-36s sys.exit(%s)" % (f, inner))
    print("VERDICTIFY_DONE %d" % len(done))
    return 0


if __name__ == "__main__":
    sys.exit(main())
