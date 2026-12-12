# -*- coding: utf-8 -*-
"""link_check.py — 族目录搬迁后的"会真执行但路径已失效"清单（只读，不改代码）。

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
    python3 _rigcheck/link_check.py            # 人读
    python3 _rigcheck/link_check.py --json     # 机读
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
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
        if os.path.basename(f) == "test_link_check.py":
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
    rows = scan(a.root)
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
