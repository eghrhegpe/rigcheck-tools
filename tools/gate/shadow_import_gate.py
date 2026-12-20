"""tools/gate/shadow_import_gate.py — 函数内 import 不得遮蔽模块级同名绑定（防 UnboundLocalError）。

为什么要有：`viewer_serve.py` 的 do_GET 里两次写过 `from urllib.parse import parse_qs`。
函数内 import 让 parse_qs 变成**该函数的局部名**；同函数里在 import 之前的调用
（`/api/jobs` 等）就没绑定 → UnboundLocalError → 整个 HTTP 500，页面只显示兜底文案
「/api/critique 不可达（裸 http.server 无 /api）」，把「路由崩了」误报成「用错服务器」。
第一次修在 run 49126833158 之后；同一天另一会话又在 `/api/gate_where` 写回第二份
（run 49131519858 第 10 步再红）——说明这类 bug 靠人记不住，必须机器判。

判据（AST，零 bpy）：
  对每个函数/方法：
    · 收集「局部绑定」= 该函数体内 Import/ImportFrom 绑定的名字
    · 收集「引用」= 该函数体内 Name(Load) 的行号
    · 若某名字 X 既在模块顶层绑定过、又在函数内绑定，且**存在引用行号 < 局部绑定行号** ⇒ 报红

  为什么要求「模块顶层也有绑定」：函数内首次 import 一个模块是正常用法（惰性导入），
  不会崩；只有「顶层已有、函数里又 import」才会让前面那段引用变成未绑定局部。

不判的情形（避免噪音，存量 200 处同族但无害）：
  · 引用行号 ≥ 局部绑定行号（import 在前，局部名已绑定，后续使用正常）
  · 名字只在本函数导入、模块顶层没有（真正的惰性导入）

用法：
  python3 tools/gate/shadow_import_gate.py            # 人读
  python3 tools/gate/shadow_import_gate.py --check    # 有命中 → rc=1（CI 用）
  python3 tools/gate/shadow_import_gate.py --json
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import argparse
import ast
import json
import sys
from pathlib import Path

ROOT = TOOL_REPO_ROOT
SKIP_DIRS = {"archive", ".work", "node_modules", "testdata", "reports", "vendor"}


def _implied(name: str) -> str:
    return name.split(".")[0]


def scan_file(path: Path) -> list[dict]:
    """单文件扫描：一次遍历，按函数作用域栈收集绑定/引用（不做嵌套重复下钻）。"""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8", errors="ignore"))
    except SyntaxError:
        return []
    top: set[str] = set()
    for n in tree.body:
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                top.add(_implied(a.asname or a.name))

    scopes: list[dict] = []
    stack: list[dict] = []

    def visit(n) -> None:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            e = {"fn": n, "binds": {}, "loads": []}
            scopes.append(e)
            stack.append(e)
            for ch in ast.iter_child_nodes(n):
                visit(ch)
            stack.pop()
        else:
            cur = stack[-1] if stack else None
            if cur is not None:
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    for a in n.names:
                        cur["binds"].setdefault(_implied(a.asname or a.name), n.lineno)
                elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                    cur["loads"].append((n.id, n.lineno))
            for ch in ast.iter_child_nodes(n):
                visit(ch)

    visit(tree)

    hits: list[dict] = []
    for sc in scopes:
        fn = sc["fn"]
        for nm, bind_line in sc["binds"].items():
            if nm not in top:
                continue
            early = [ln for i, ln in sc["loads"] if i == nm and ln < bind_line]
            if early:
                hits.append({"file": str(path), "func": fn.name, "name": nm,
                             "import_line": bind_line, "first_use_line": min(early)})
    return hits


def scan(root: Path = ROOT) -> list[dict]:
    out: list[dict] = []
    for p in sorted(Path(root).rglob("*.py")):
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        out.extend(scan_file(p))
    return out


def main(argv=None) -> int:
    import rigcheck_util
    rigcheck_util.ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="函数内 import 遮蔽检测")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    hits = scan()
    if a.json:
        print(json.dumps(hits, ensure_ascii=False, indent=1))
    else:
        if not hits:
            print("shadow-import：0 处（函数内 import 未遮蔽模块级同名绑定）")
        for h in hits:
            print(f"× {h['file']}:{h['import_line']} {h['func']}() 内 import `{h['name']}`，"
                  f"但第 {h['first_use_line']} 行已用过它 → 必 UnboundLocalError")
        if hits:
            print(f"shadow-import：{len(hits)} 处")
    return 1 if (a.check and hits) else 0


if __name__ == "__main__":
    raise SystemExit(main())
