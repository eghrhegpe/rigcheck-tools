# -*- coding: utf-8 -*-
"""B4 第二批的等价性探针：14 个工具接上 `RESULT` 末行。

两条硬证据：
  1. **AST 逐节点等价**：与基线（`a2eb666`）比，模块体只允许三处差异 ——
     新增 bootstrap 一行、新增 `from core.verdict import emit_rc`、最后一条语句
     `sys.exit(X)` → `raise SystemExit(emit_rc(X))`（X 的 unparse 必须逐字相同）。
     逻辑一个字没动，这是"补出口"而不是"改判据"的机器证明。
  2. **可运行的那些真跑一遍**：旧（基线）/ 新，rc 相同、stdout 去掉 RESULT 行后逐行相同。

用法：python3 probe_verdict_batch2.py
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

from pathlib import Path
import ast
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
BASE = os.environ.get("BASE", "a2eb666")   # B4 第一批之后、第二批之前；钉死，别跟 HEAD
fails = []

# 这批接的 14 个（见 docs §20 名单）
COHORT = """anim_idle_control.py anim_ik_run.py anim_ik_walk.py anim_min.py bind_audit.py
tools/viewer/composite_verdict.py tools/part/parts_tab_check.py bind/bind_probe_deform.py probe_seg_dist_equiv.py script_snapshot.py
uv_hot_check.py tools/gate/v3d_check.py variant_redesign_check.py tools/gate/vmode_check.py""".split()

# 纯 python、不需要资产就能跑的（其余要 bpy / 资产，只做静态证明）
RUNNABLE = ["infrastructure/inventory/script_snapshot.py"]


def ck(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + ("  " + detail if detail else ""))
    if not ok:
        fails.append(name)


def body(path, src=None):
    src = src if src is not None else Path(path).read_text(encoding="utf-8")
    return ast.parse(src).body


def dump(nodes):
    return [ast.dump(n, include_attributes=False) for n in nodes]


MARK = "__VERDICT_EXIT__"


class _Mark(ast.NodeTransformer):
    """把两边的"出口语句"换成同一个占位符，好让其余结构逐节点比。

    旧的：`sys.exit(X)`（一条 Expr，可能在 if __name__ 里）
    新的：`raise SystemExit(emit_rc(X))`
    """

    def __init__(self, old):
        self.old = old
        self.hits = []        # 取出 X 的 unparse

    def visit_Expr(self, node):
        if self.old and isinstance(node.value, ast.Call) and ast.unparse(node.value.func) == "sys.exit":
            self.hits.append(ast.unparse(node.value.args[0]) if node.value.args else "")
            return ast.copy_location(ast.Expr(value=ast.Constant(value=MARK)), node)
        return self.generic_visit(node)

    def visit_Raise(self, node):
        if not self.old:
            x = is_emit_exit(node)
            if x is not None:
                self.hits.append(x)
                return ast.copy_location(ast.Expr(value=ast.Constant(value=MARK)), node)
        return self.generic_visit(node)


def is_emit_exit(n):
    """`raise SystemExit(emit_rc(X))` 里取出 X 的 unparse；不是就 None。"""
    if not (isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call)):
        return None
    if ast.unparse(n.exc.func) != "SystemExit" or len(n.exc.args) != 1:
        return None
    arg = n.exc.args[0]
    if not (isinstance(arg, ast.Call) and ast.unparse(arg.func) == "emit_rc" and len(arg.args) == 1):
        return None
    return ast.unparse(arg.args[0])


def old_source(rel):
    r = run_capture(["git", "show", "%s:%s" % (BASE, rel)], cwd=ROOT)
    return r.stdout if r.returncode == 0 else None


def is_added(n):
    if isinstance(n, ast.ImportFrom) and n.module == "core.verdict":
        return True
    t = ast.unparse(n)
    return t.startswith("sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))")


def probe_static():
    for f in COHORT:
        old = old_source(f)
        if old is None:
            ck(f + " 基线可取", False, "git show 失败")
            continue
        cur = Path(os.path.join(ROOT, f))
        if not cur.exists():
            cur = Path(os.path.join(ROOT, "diagnostics", "probes", f))
        new = cur.read_text(encoding="utf-8")
        ob = [n for n in body(f, old) if not is_added(n)]
        nn = [n for n in body(f, new) if not is_added(n)]
        mo, mn = _Mark(True), _Mark(False)
        mor = mo.visit(ast.Module(body=ob, type_ignores=[]))
        mnr = mn.visit(ast.Module(body=nn, type_ignores=[]))
        same_struct = ast.dump(mor, include_attributes=False) == ast.dump(mnr, include_attributes=False)
        ok_exit = len(mo.hits) == 1 and len(mn.hits) == 1 and mo.hits == mn.hits
        ck("%-28s 逻辑逐节点不变" % f, same_struct,
           "语句数 %d→%d（扣掉 bootstrap/import）" % (len(ob), len(nn)))
        ck("%-28s 只换出口、X 逐字相同" % f, ok_exit,
           "sys.exit(%s) → emit_rc(%s)" % (mo.hits[0][:26] if mo.hits else "?",
                                           mn.hits[0][:26] if mn.hits else "?"))
        ck("%-28s 老判决文本还在" % f, ("VERDICT" in new) == ("VERDICT" in old))


def run(path, args=()):
    p = run_capture([sys.executable, path] + list(args), cwd=ROOT, timeout=300)
    return p.returncode, p.stdout


def probe_runtime():
    tmp = tempfile.mkdtemp(prefix="b4_")
    for f in RUNNABLE:
        old = old_source(f)
        op = os.path.join(ROOT, "_b4old_" + f)      # 落回原地：这些脚本按 __file__ 找 core
        with open(op, "w", encoding="utf-8") as fh:
            fh.write(old)
        try:
            a_rc, a_out = run(op, ["--check"])
            b_rc, b_out = run(os.path.join(ROOT, f), ["--check"])
        finally:
            os.unlink(op)
        strip = [ln for ln in b_out.splitlines() if not ln.startswith("RESULT ")]
        last = [ln for ln in b_out.splitlines() if ln.startswith("RESULT ")]
        ck("%-22s rc 相同" % f, a_rc == b_rc, "%d vs %d" % (a_rc, b_rc))
        ck("%-22s stdout 去 RESULT 后逐行相同" % f, strip == a_out.splitlines())
        ck("%-22s 末行是 RESULT 且 rc 字段自洽" % f,
           bool(last) and json.loads(last[-1][7:])["rc"] == b_rc,
           last[-1][:60] if last else "无 RESULT")
    print("  (临时目录 %s)" % tmp)


if __name__ == "__main__":
    probe_static()
    probe_runtime()
    print("VERDICT", "PASS" if not fails else "FAIL", fails)
    from core.verdict import emit
    raise SystemExit(emit("pass" if not fails else "fail", failed=fails))
