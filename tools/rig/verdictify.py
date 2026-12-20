# -*- coding: utf-8 -*-
"""tools/rig/verdictify.py — 把出口换成 `raise SystemExit(emit_rc(X))`（B4 批量接末行）。

纪律（与 §19 一致）：**X 的求值不变、rc 不变、人读文本不变**，只多一行 `RESULT {json}`。
所以这不是"改判据"，是"补出口"。

认两种写法（同一件事）：
    sys.exit(X)              →  raise SystemExit(emit_rc(X))
    raise SystemExit(X)      →  raise SystemExit(emit_rc(X))

三个踩过的坑，都写进代码里了：
1. import 插哪：按 **AST** 找最后一条模块级 import。文本扫会撞上 docstring 里以 `from` 开头的
   说明行，把 `from __future__` 挤到后面 —— `composite_verdict` / `probe_deform` 当场编译失败。
2. bootstrap 不能假定 `os`/`sys` 已导入：`rig_profile.py` 只有 `import sys`，旧 BOOT 直接 NameError
   （模拟盘上 6 个文件 rc 0→1）。现在用 `__import__` 自给自足。
3. 出口跨多行时不能单行切段：`raise SystemExit(testkit.sweep(globals(), ...))` 在盘上一排，
   单行切会把字符串切断。改成**两点插字**（在左括号后插 `emit_rc(`、在原右括号后插 `)`）。

用法：
    python3 tools/rig/verdictify.py --check            # 只体检，列出能不能接
    python3 tools/rig/verdictify.py --all              # 对所有合格文件接上
    python3 tools/rig/verdictify.py -- <file...>       # 指定文件
    运行后必跑: probe_verdict_batch2.py / verdict_plan.py --apply
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/rig)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402  工具仓根唯一来源
from rigcheck_util import exit_cli, run_capture, git_argv, git_run, py_argv  # noqa: E402
from core import cli

import argparse
import ast
import io
import os
import sys

ROOT = str(TOOL_REPO_ROOT)
BOOT = ('__import__("sys").path.insert(0, '
        '__import__("os").path.dirname(__import__("os").path.abspath(__file__)))\n')
IMPORT = "from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）\n"


def exit_calls(tree):
    return cli.exit_calls(tree)


def _messagey(node):
    """实参是不是"消息"（字符串拼出来的东西）。这种退出 rc 恒为 1，接上去会把消息当 rc。"""
    if isinstance(node, (ast.JoinedStr,)):
        return True
    if isinstance(node, ast.Constant):
        return isinstance(node.value, str)
    if isinstance(node, ast.BinOp):
        return _messagey(node.left) or _messagey(node.right)
    if isinstance(node, (ast.BoolOp,)):
        return any(_messagey(v) for v in node.values)
    if isinstance(node, ast.IfExp):
        return _messagey(node.body) or _messagey(node.orelse)
    return False


def _args_of(call):
    return call.args if isinstance(call, ast.Call) else call.exc.args


def classify(path):
    """→ (ok, reason)。合格条件：唯一出口、恰好一个实参且不是消息字符串、还没接过。"""
    src = io.open(path, encoding="utf-8", errors="replace").read()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return False, "语法错:%s" % e.msg
    calls = exit_calls(tree)
    if len(calls) != 1:
        return False, "出口出现 %d 次（要恰好 1 次，多处改不清）" % len(calls)
    args = _args_of(calls[0])
    if len(args) != 1:
        return False, "出口无参数（rc 由 None 决定，接不接都一样，先不动）"
    a0 = args[0]
    if _messagey(a0):
        # sys.exit("用法说明")：字符串走 stderr、rc 记 1；emit_rc 会把这个字符串当 rc 塞进 JSON
        return False, "实参是字符串（消息型退出），不接"
    if "emit_rc(" in src:
        return False, "已接过"
    if IMPORT in src:
        return False, "已有 import 但没接（异常，人工看）"
    return True, ast.unparse(calls[0])[:60]


def bootstrap_ok(src):
    return ('from core.verdict import emit_rc' in src
            and '__import__("sys").path.insert' in src) or \
           'sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))' in src


def _insert(lines, ln, col, text):
    """在 (行号 1 基, 列) 处插字，跨行也安全。"""
    cur = lines[ln - 1]
    lines[ln - 1] = cur[:col] + text + cur[col:]


def convert(path):
    src = io.open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    call = exit_calls(tree)[0]
    lines = src.splitlines(keepends=True)

    if isinstance(call, ast.Raise):
        open_at = (call.lineno, call.col_offset + len("raise SystemExit("))
        assert lines[call.lineno - 1][call.col_offset:].startswith("raise"), (path, "raise 行形状异常")
        _insert(lines, open_at[0], open_at[1], "emit_rc(")
        close_at = (call.end_lineno, call.end_col_offset - 1 + len("emit_rc("))
    else:
        open_at = (call.lineno, call.col_offset + len("sys.exit("))
        line0 = lines[call.lineno - 1]
        assert line0[call.col_offset:].startswith("sys.exit("), (path, "sys.exit 行形状异常：%r" % line0)
        lines[call.lineno - 1] = (line0[:call.col_offset] + "raise SystemExit(emit_rc("
                                  + line0[open_at[1]:])
        shift = len("raise SystemExit(emit_rc(") - len("sys.exit(")
        close_at = (call.end_lineno, call.end_col_offset - 1 + shift)
    _insert(lines, close_at[0], close_at[1] + 1, ")")      # 补 emit_rc 的右括号（落在原右括号之后）
    out = "".join(lines)

    # import：按 **AST** 找最后一条模块级 import，插在它后面；没有 bootstrap 就先补 bootstrap。
    # __future__ 必须留在最前面（它只能出现在 docstring 之后）。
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
    ast.parse(out)                                   # 写盘后立刻自检语法，坏了当场炸
    return ast.unparse(exit_calls(ast.parse(out))[0])[:60]


def convert_tail(path):
    """出口只在失败路径的脚本：**在模块末尾补一条成功出口**。

    原状：`if FAIL: raise SystemExit(1)` 之后就走完了，成功时 rc 0 但没有任何结论行。
    补法：模块最后加一条 `raise SystemExit(emit_rc(0))` —— 它只在"上面都没退出"时执行，
    所以 rc 不变（0 还是 0）、人读 stdout 不变，只多一行 RESULT。
    这不是改判据：判据那条 sys.exit 一个字没动，只是补上它缺的另一半。
    """
    src = io.open(path, encoding="utf-8").read()
    if "emit_rc(" in src:
        raise AssertionError("%s 已接过" % path)
    tree = ast.parse(src)
    lines = src.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    if lines and lines[-1].strip():
        lines.append("\n")
    lines.append("# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）\n")
    lines.append("raise SystemExit(emit_rc(0))\n")
    out = "".join(lines)

    tree2 = ast.parse(out)
    imports = [n for n in tree2.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    ls = out.splitlines(keepends=True)
    if imports:
        at = imports[-1].end_lineno
        add = [IMPORT] if bootstrap_ok(out) else [BOOT, IMPORT]
        ls[at:at] = add
    else:
        doc = tree2.body[0] if tree2.body and isinstance(tree2.body[0], ast.Expr) else None
        at = doc.end_lineno if doc else 0
        ls[at:at] = [BOOT, IMPORT, "\n"]
    out = "".join(ls)
    io.open(path, "w", encoding="utf-8").write(out)
    ast.parse(out)
    return "tail: emit_rc(0)"


def candidates(only_verdict=True):
    """仓内合格文件（按路径排序）。默认只要"自己已经印 VERDICT / PASS / FAIL"的，
    from rigcheck_util import exit_cli
    避免把 400+ 个纯 `sys.exit(exit_cli(main))` 的工具一次性全接上——那批要独立评审。"""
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
        rc = run_capture(py_argv("-m", "py_compile", p))
        if rc.returncode != 0:
            print("FAIL %-36s 编译失败，已回滚" % f)
            git_run(None, "checkout", "--", p)
            continue
        done.append((f, inner))
        print("OK   %-36s %s" % (f, inner))
    print("VERDICTIFY_DONE %d" % len(done))
    return 0


if __name__ == "__main__":
    raise SystemExit(exit_cli(main))
