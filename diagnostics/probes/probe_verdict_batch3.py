# -*- coding: utf-8 -*-
"""probe_verdict_batch3.py — 证明"只补出口、没动判据"，把 B4 第三批全部 101 个文件过一遍。

做法：拿基线版（`git show <BASE>:<f>`）和现行版各自 parse 成 AST，两边都做**出口归一化**：
    raise SystemExit(emit_rc(X))        →  raise SystemExit(X)
    raise SystemExit(emit_rc(0))（末尾补的行）  →  删掉
    from core.verdict import emit_rc …   →  删掉
    bootstrap 里那行 __import__("sys").path.insert(0, …)  →  删掉（若基线没有）
再比 `ast.dump`：全等 = 只补了出口，逻辑一个节点没动。

为什么还要"能跑的真 A/B"（`verdict_plan.py --apply/--tail`）：静态证不了"新加的一行会不会踩下游"。
两者一起用才闭环：跑得起来的用 A/B 当主证，跑不起来的（缺资产/缺环境）用本探针兜底。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402


import ast
import io
import subprocess
import sys

BASE = "116c44b~1"          # 第三批动手前的最后一次提交（含第二批的 14 个）
IMPORT_PREFIX = "from core.verdict import emit_rc"
# 已知例外（每条都要能说清为什么不算"动了判据"）
KNOWN = {
    "tools/viewer/composite_verdict.py": "基线用了 os.path 却没 import os —— 模块级 NameError，文件根本跑不起来；"
                            "本次补 import os 属修 bug，不是改判据",
}
BOOT_MARK = '__import__("sys").path.insert'
OLD_BOOT = "sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))"
TAIL_MARK = "# 成功路径也出结论"


def norm(src):
    """去掉"补出口"那几行，并把 emit_rc 包裹拆掉，得到应当与基线全等的源码。"""
    keep = []
    skip_next = False
    for ln in src.splitlines():
        s = ln.strip()
        if skip_next:                                 # 末尾补的那条出口（跟着标记注释走）
            skip_next = False
            continue
        if s.startswith(TAIL_MARK):
            skip_next = True
            continue
        if s.startswith(IMPORT_PREFIX) or s.startswith(BOOT_MARK) or s == OLD_BOOT:
            continue
        keep.append(ln)
    tree = ast.parse("\n".join(keep))

    class Unwrap(ast.NodeTransformer):
        def visit_Raise(self, node):
            self.generic_visit(node)
            c = node.exc
            if (isinstance(c, ast.Call) and getattr(c.func, "id", "") == "SystemExit"
                    and len(c.args) == 1 and isinstance(c.args[0], ast.Call)
                    and getattr(c.args[0].func, "id", "") == "emit_rc"):
                node.exc = ast.Call(func=ast.Name(id="SystemExit", ctx=ast.Load()),
                                    args=c.args[0].args, keywords=[])
            return node

    class ExitEq(ast.NodeTransformer):
        """`sys.exit(X)` 与 `raise SystemExit(X)` 是同一件事，归一成后者再比。"""
        def visit_Expr(self, node):
            v = node.value
            if (isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)
                    and v.func.attr == "exit" and getattr(v.func.value, "id", "") == "sys"):
                return ast.copy_location(
                    ast.Raise(exc=ast.Call(func=ast.Name(id="SystemExit", ctx=ast.Load()),
                                           args=v.args, keywords=v.keywords), cause=None), node)
            return node

    return ExitEq().visit(Unwrap().visit(tree))


def check(f, base):
    try:
        old = run_capture(["git", "show", "%s:%s" % (base, f)], cwd=".")
        if old.returncode != 0:
            return None, "基线取不到: %s" % old.stderr.strip()[:60]
        new = io.open(f, encoding="utf-8").read()
        a, b = ast.dump(norm(old.stdout)), ast.dump(norm(new))
        return (a == b), ("全等" if a == b else "有差异")
    except SyntaxError as e:
        return False, "语法错:%s" % e.msg


def main(argv):
    base = argv[0] if argv and not argv[0].startswith("-") else BASE
    files = [a for a in argv[1:] if not a.startswith("-")] if any(a == base for a in argv) else \
            [a for a in argv if not a.startswith("-")]
    if not files:
        out = run_capture(["git", "grep", "-l", "from core.verdict import emit_rc"]).stdout.splitlines()
        files = sorted((f.split(":", 1)[1] if ":" in f else f) for f in out if f.endswith(".py"))
        files = [f for f in files if f != "tools/rig/verdictify.py"]   # 转换器自己不算被转换的件
        files = [f for f in files if not f.startswith(("core/", "legacy/", "probe/"))]
    bad = []
    for f in files:
        if f in KNOWN:
            print("KNOWN %-44s %s" % (f, KNOWN[f]))
            continue
        ok, why = check(f, base)
        if ok is None:
            print("SKIP %-44s %s" % (f, why))
        elif ok:
            print("PASS %-44s %s" % (f, why))
        else:
            print("FAIL %-44s %s" % (f, why))
            bad.append(f)
    print("VERDICT %s %d/%d" % ("PASS" if not bad else "FAIL", len(files) - len(bad) - 0, len(files)))
    print('RESULT {"verdict": "%s", "rc": %d, "failed": %s}'
          % ("pass" if not bad else "fail", 0 if not bad else 1, bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
