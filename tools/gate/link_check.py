# -*- coding: utf-8 -*-
"""tools/gate/link_check.py — 族目录搬迁后的"会真执行但路径已失效"清单（只读，不改代码）。

为什么需要：分层改造把脚本搬进 part/ anim/ uv/ core/ hair/ head/ bone/ … 之后，
凡是自己拼 `os.path.join(HERE, "x.py")` 的调用点都会静默指向不存在的文件——
脚本不会报"路径错"，只会在真正跑到那一步时 FileNotFoundError，或者在
Blender 里变成一句 `Python file ... could not be opened`。

判据（三条全部满足才算）：
  1. 字面量 `"xxx.py"`，且 xxx.py **不在仓库根**、但**在某个族目录里**；
  2. 上下 3 行里有 `subprocess/os.system/sys.executable/check_call`（真会执行）；
  3. 同一上下文**没有**走解读入口：`find_script` / `_find(` / `src_path(`。

只报告，不自动改写：改法取决于调用方（多数应换成 `registry.find_script`）。

用法：
    python3 _rigcheck/tools/gate/link_check.py            # 人读
    python3 _rigcheck/tools/gate/link_check.py --json     # 机读
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import argparse
import glob
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [_HERE]


def _resolve_families(root):
    """复用 registry 的族目录判定（目录内脚本全以 `<目录名>_` 开头）。"""
    import registry
    from pathlib import Path
    fams = registry.family_dirs(Path(root))
    subs = {}
    for d in fams:
        for p in d.glob("*.py"):
            subs[p.name] = str(p.relative_to(root))
    return subs


# 真访问文件的两类：执行它（subprocess…）和读它（read_text/open/ast.parse 前的读取）。
# 只认执行会漏掉"读源码做静态断言"的测试——实测 test_anim_limits / test_bone_cover 就是这样崩的。
_CALL = re.compile(r"(subprocess\.(?:run|check_output|Popen|call)|os\.system|check_call|sys\.executable"
                   r"|read_text\(|read_bytes\(|open\()")
_LIT = re.compile(r"""["']([A-Za-z0-9_]+\.py)["']""")
_RESOLVED = re.compile(r"find_script|_find\(|src_path\(")
# 测试夹具/模板里写的路径是**字符串内容**，不是本进程真去执行的东西。
_FIXTURE = re.compile(r"write_text\(|_w\(|Path\(.*\)\.write_text|textwrap")


def scan(root="."):
    root = os.path.abspath(root)
    subs = _resolve_families(root)
    root_files = {os.path.basename(p) for p in glob.glob(os.path.join(root, "*.py"))}
    out = []
    for f in glob.glob(os.path.join(root, "**", "*.py"), recursive=True):
        if "__pycache__" in f:
            continue
        # 本工具自己的测试必须**含有**示例断链（否则测不到），扫它就是自指假阳。
        if os.path.basename(f) == "test_tools/gate/link_check.py":
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                lines = fh.read().split("\n")
        except (OSError, UnicodeDecodeError):
            continue
        for i, ln in enumerate(lines):
            m = _LIT.search(ln)
            if not m:
                continue
            name = m.group(1)
            if name in root_files or name not in subs:
                continue
            if name == "__init__.py":
                continue
            ctx = "\n".join(lines[max(0, i - 3):i + 4])
            if not _CALL.search(ctx) or _RESOLVED.search(ctx) or _FIXTURE.search(ctx):
                continue
            # 调用方自己就在那个族目录里，`join(dirname(__file__), name)` 本来就对
            rel_dir = os.path.dirname(os.path.relpath(f, root))
            if os.path.dirname(subs[name]) == rel_dir:
                continue
            # 字面量左边紧邻族目录名 = "按目录拼"的已解析路径，如
            # (HERE / "hair" / "hair_attr.py")；报它就是假阳。
            left = ln.split(name)[0][-48:]
            moved_dirs = {os.path.dirname(v) for v in subs.values() if os.path.dirname(v)}
            if any(f'"{d}"' in left or f"'{d}'" in left for d in moved_dirs):
                continue
            out.append({
                "file": os.path.relpath(f, root).replace(os.sep, "/"),
                "line": i + 1,
                "name": name,
                "moved_to": subs[name],
                "code": ln.strip()[:120],
            })
    return out



_SAME_DIR = re.compile(r"dirname\(.*__file__.*\)\s*,\s*[\"']([A-Za-z0-9_]+\.py)[\"']")


def same_dir_joins(root="."):
    """同目录拼接断链：`join(dirname(__file__), "x.py")` 但 x.py 已不在同目录、在某个族目录里。

    为什么单列（2026-12-17 实测）：`bind/bind_flow.py` 搬进 bind/ 后仍拼同目录的
    `split_contract.py`（真身在 split/）。赋值行和 subprocess 隔了 12 行，前两条判据
    ±3 行上下文都够不着，一直没被报——新会话只能写临时启动脚本绕过。
    只看「同目录」一种形态：带子目录的（HERE / "anim" / "x.py"）不匹配，不误报。
    """
    root = os.path.abspath(root)
    subs = _resolve_families(root)
    out = []
    for f in glob.glob(os.path.join(root, "**", "*.py"), recursive=True):
        if "__pycache__" in f or os.path.basename(f) == "test_tools/gate/link_check.py":
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                lines = fh.read().split("\n")
        except (OSError, UnicodeDecodeError):
            continue
        d = os.path.dirname(f)
        for i, ln in enumerate(lines):
            m = _SAME_DIR.search(ln)
            if not m:
                continue
            name = m.group(1)
            if name == "__init__.py" or os.path.exists(os.path.join(d, name)):
                continue
            if name not in subs or os.path.dirname(subs[name]) == os.path.dirname(os.path.relpath(f, root)):
                continue
            out.append({
                "file": os.path.relpath(f, root).replace(os.sep, "/"),
                "line": i + 1, "name": name, "moved_to": subs[name],
                "code": ln.strip()[:120], "kind": "same_dir",
            })
    return out


def _docstring_nodes(tree):
    """模块/函数/类的首个字符串表达式是 docstring，不是可执行路径。"""
    import ast
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) \
                    and isinstance(body[0].value.value, str):
                out.add(id(body[0].value))
    return out


_TEXT_ONLY = {"name_lint_baseline.py", "body_meter_page.py"}  # 生成的 HTML/报告文本，路径是产物内容


def arch_refs(root="."):
    """第三条判据：`_rigcheck/<名>.py` 形态的引用（从仓库根拼的写法）。

    为什么单列：`os.path.join(ROOT, "_rigcheck/bind_flow.py")` 这种写法，
    既不是 `HERE / "x.py"`、也不是裸字面量，前两条判据都看不见——
    test_gate_regression 里 4 处（bind_flow / split_contract×3 / split_risk）
    就是这么断了却没被报，靠测试自己 FileNotFoundError 才暴露。

    判据只靠存在性，不设豁免名单：
      - `_rigcheck/<名>.py` 存在 → 正常
      - 不存在，但 <名> 在某个族目录里 → **真断链**（搬走了，调用点没跟）
      - 哪里都不存在 → 测试夹具假名（foo.py / gone.py / 不存在.py），不报
    注释天然被排除（不是 AST 节点）；docstring 单独排除。
    """
    import ast
    from pathlib import Path
    R = Path(root).resolve()   # link_check 的 root 语义就是 _rigcheck 自身
    H = R
    fams = _resolve_families(R)
    pat = re.compile(r"(?:(?<=^)|(?<=[\s\"'=(/]))_rigcheck/([\w][\w./-]*\.py)(?=[\s\"'),]|$)")
    out, seen = [], set()
    for f in R.rglob("*.py"):
        rel = f.relative_to(R)
        if any(s in rel.parts for s in ("archive", ".work", "__pycache__", ".git", "reports", "_ref")):
            continue
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        if rel.name == "test_tools/gate/link_check.py":   # 本工具的测试必须含示例断链，扫它就是自指假阳
            continue
        if rel.name in _TEXT_ONLY or rel.parent.name == "tests" and rel.name.startswith("test_docs_"):
            continue
        docs = _docstring_nodes(tree)
        for n in ast.walk(tree):
            if not (isinstance(n, ast.Constant) and isinstance(n.value, str)) or id(n) in docs:
                continue
            for m in pat.finditer(n.value):
                name = m.group(1)
                if (H / name).exists():
                    continue
                base = Path(name).name
                if base not in fams:
                    continue          # 哪里都不存在 = 夹具假名
                key = (str(rel), n.lineno, base)
                if key in seen:
                    continue
                seen.add(key)
                out.append({"file": str(rel).replace(os.sep, "/"), "line": n.lineno,
                            "name": base, "moved_to": fams[base],
                            "code": n.value.strip()[:120], "kind": "arch"})
    return out


def stale_copies(root="."):
    """根级与族目录同名 .py —— 搬迁遗留的旧副本。

    不阻断（搬迁还在进行中），但要报出来：两份同时存在意味着
    `import <name>` 会命中根级那份，而真源在族目录里；改真源不生效、
    改旧副本被覆盖，是典型的"改了没反应"来源。实测 14 对全是 glb_*。
    """
    from pathlib import Path
    H = Path(root).resolve()
    fams = _resolve_families(H)
    stale_names = {p.name for p in H.glob("*.py") if p.name in fams and (H / fams[p.name]).exists()}
    stems = {n[:-3] for n in stale_names}

    # 谁在"裸 import 这个名字"——只有他们会被根级旧份挡住；用 find_script/subprocess 的不受影响
    # （路径调用会先命中根份，删掉后自然落到族份）。
    import ast
    dep = {}
    for f in H.rglob("*.py"):
        rel = f.relative_to(H)
        if any(s in rel.parts for s in ("archive", ".work", "__pycache__", ".git")):
            continue
        try:
            tree = ast.parse(f.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for n in ast.walk(tree):
            mods = ([a.name for a in n.names] if isinstance(n, ast.Import) else
                    [n.module] if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module else [])
            for m in mods:
                own_dir = os.path.dirname(fams.get(m + ".py", ""))  # fams 值是 "glb/x.py"，取目录
                if m in stems and not (rel.parts and rel.parts[0] == own_dir):
                    dep.setdefault(m, []).append(f"{rel}:{n.lineno}")

    out = []
    for p in sorted(H.glob("*.py")):
        key = p.name
        if key not in fams:
            continue
        q = H / fams[key]
        if not q.exists():
            continue
        la = len(p.read_text(encoding="utf-8", errors="replace").splitlines())
        lb = len(q.read_text(encoding="utf-8", errors="replace").splitlines())
        users = dep.get(p.stem, [])
        out.append({"name": key, "family": fams[key], "lines_root": la, "lines_family": lb,
                    "root_imported_by": users, "droppable": not users})
    return out


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="link_check")
    ap.add_argument("--root", default=".")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--strict", action="store_true", help="有断链则退 1（默认只报告）")
    a = ap.parse_args(argv)
    rows = scan(a.root) + arch_refs(a.root) + same_dir_joins(a.root)
    stale = stale_copies(a.root)
    if a.json:
        print(json.dumps({"broken": rows, "stale_copies": stale}, ensure_ascii=False, indent=1))
    else:
        if not rows:
            print("没有会真执行但路径已失效的调用点。")
        for r in rows:
            print(f"{r['file']}:{r['line']}  {r['name']} -> {r['moved_to']}")
            print(f"    {r['code']}")
        print(f"\n{len(rows)} 处断链")
        if stale:
            print(f"{len(stale)} 对搬迁遗留副本（不阻断，但 import 会命中根级旧份）：")
            for s0 in stale:
                tag = "可删" if s0["droppable"] else f"被依赖 {s0['root_imported_by']}"
                print(f"  {s0['name']:28s} {s0['family']:6s} 根 {s0['lines_root']:4d} / 族 {s0['lines_family']:4d}  {tag}")
    return (1 if rows else 0) if a.strict else 0


if __name__ == "__main__":
    raise SystemExit(main())
