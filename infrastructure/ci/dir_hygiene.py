# -*- coding: utf-8 -*-
"""dir_hygiene.py — 把「目录失控」从主观感觉变成可复核读数。

## 为什么做这个而不是直接重排

2026-12-13 外部评审说根目录 590 个单文件、55 个子目录是「边长边堆」。判断是对的，
但直接重排有三个问题：

1. **不知道谁在依赖谁**。把 `part_peek.py` 挪进 `part/`，任何一处
   `import part_peek` 都会断，而这类 import 散在几百个脚本里、还有字符串形式的动态导入。
2. **并发会话在动同一个仓库**。重排会产生大面积冲突。
3. **重排之后更容易长回去**。没有门禁的目录整理，三个月后又是一样。

所以先做**读数**：哪些文件真没人 import（可安全归档）、哪些命名是单复数分裂、
哪些目录是历史的。有了这份读数，收敛才是一次可验证的搬迁，而不是又一次手抖。

## 输出三块

- `layout`：平铺文件/目录数、根目录 .py 数
- `name_split`：同时存在 `x` 与 `x+"s"` 的目录对（自动识别，不写死清单）
- `orphans`：全部规范脚本中，**没有任何其他 .py 引用**的（死文件候选，需人工确认再归档）

「没有任何引用」不等于「可以删」：它可能被 Blender 菜单、外部脚本、或
`run.py` 的子命令表按字符串调用。所以本工具只给候选，**不动文件**。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import write_json  # noqa: E402

import ast
import json
import re
import sys
from pathlib import Path

ROOT = TOOL_REPO_ROOT

SKIP_DIRS = {".git", ".work", "__pycache__", "node_modules", ".venv", "venv", "reports"}


def _walk_py(root: Path):
    for p in root.rglob("*.py"):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        yield p


def referenced_modules(root: Path = ROOT):
    """扫全仓所有 .py 的 import，收集被引用的模块名。

    只做静态 import 与 `from X import`；**不含**字符串形式的动态导入
    （`importlib.import_module("xxx")`、`__import__("xxx")`）。
    这类导入确实存在，所以结论是「没有任何**静态**引用」，不是「没人用」。
    """
    refs = set()
    files = 0
    for p in _walk_py(root):
        files += 1
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    refs.add(a.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    refs.add(node.module.split(".")[0])
                for a in node.names:
                    refs.add(a.name)
    return refs, files


def layout(root: Path = ROOT):
    entries = [p for p in root.iterdir() if p.name not in SKIP_DIRS]
    files = [p for p in entries if p.is_file()]
    dirs = [p for p in entries if p.is_dir()]
    return dict(
        entries=len(entries),
        flat_files=len(files),
        flat_py=sum(1 for p in files if p.suffix == ".py"),
        dirs=len(dirs),
    )


def name_split(root: Path = ROOT):
    """自动找单复数并存的目录对：x 与 x+s 同时存在。

    不写死 part/parts 这种清单——那样下次新增 probe/probes 就又漏了。
    """
    dirs = {p.name for p in root.iterdir() if p.is_dir() and p.name not in SKIP_DIRS}
    out = []
    for d in sorted(dirs):
        if not d.endswith("s"):
            continue
        single = d[:-1]
        if single in dirs:
            def n(x):
                return sum(1 for q in (root / x).rglob("*.py")
                           if not any(t in SKIP_DIRS for t in q.parts))
            out.append(dict(single=single, plural=d, single_py=n(single), plural_py=n(d)))
    return out


def text_blob(root: Path = ROOT):
    """全仓 py 源码拼成一个大字符串，用于查「字符串形式的引用」。

    必须查：本仓的 blender_script 不靠 import，全在 `rigcheck_tools.py` 的台账里
    以 `{"file": "add_toe_bones.py", "runner": "blender_script"}` 注册。
    只看 import 会把 300 多个活脚本误判成死文件——2026-12-13 实测就误报了 311 个。
    """
    parts = []
    for p in _walk_py(root):
        try:
            parts.append(p.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return "\n".join(parts)


def _has_quoted_ref(blob: str, stem: str) -> bool:
    """有**带引号**的引用：`"add_toe_bones.py"` / `'add_toe_bones'`。

    和「裸出现」分开：裸出现可能只是注释里提了一句文件名，
    那救不了这个文件——删了注释里的名字没人会崩。
    """
    esc = re.escape(stem)
    return bool(re.search(rf'["\']{esc}\.py["\']', blob) or re.search(rf'["\']{esc}["\']', blob))


def orphans(root: Path = ROOT, refs=None, blob=None):
    """规范脚本（根级 + 族目录 + 分层）的三档存活判定。

    - `imported`：被 import（最强，挪位置必断）
    - `quoted`  ：被带引号的字符串引用（台账 `{"file": "x.py"}`、子命令表）
    - `mention` ：只在不带引号的文本里出现（多半是注释）——**最可能是真死文件**
    """
    if refs is None:
        refs, _ = referenced_modules(root)
    if blob is None:
        blob = text_blob(root)
    live, mention_only, dead = [], [], []
    try:
        import registry
        paths = registry.script_paths(Path(root))
    except Exception:  # noqa: BLE001
        paths = sorted(Path(root).glob("*.py"))
    for p in sorted(paths):
        stem = p.stem
        if stem == "__init__":
            continue
        try:
            shown = p.relative_to(root).as_posix()
        except Exception:  # noqa: BLE001
            shown = p.name
        item = dict(file=shown, bytes=p.stat().st_size)
        if stem in refs:
            live.append(item)
        elif _has_quoted_ref(blob, stem):
            # 排除「只有自己文件里提到自己」：docstring 里写一句文件名不算被引用。
            # 用出现次数判断（≥2 才可能是外部），不做 O(n²) 的逐文件排除。
            n_self = _has_quoted_ref(p.read_text(encoding="utf-8", errors="replace"), stem)
            n_all = len(re.findall(rf'["\']{re.escape(stem)}(?:\.py)?["\']', blob))
            if n_self and n_all <= 1:
                mention_only.append(dict(item, via="self_only"))
            else:
                live.append(dict(item, via="quoted"))
        elif f"{stem}.py" in blob:
            mention_only.append(item)
        else:
            dead.append(item)
    return dict(live=len(live), mention_only=mention_only, dead=dead)


def report(root: Path = ROOT):
    refs, n_files = referenced_modules(root)
    lay = layout(root)
    split = name_split(root)
    orph = orphans(root, refs, text_blob(root))
    orph_n = len(orph["mention_only"]) + len(orph["dead"])
    return dict(
        check="dir_hygiene",
        scanned_py=n_files,
        layout=lay,
        name_split=split,
        live_files=orph["live"],
        mention_only_count=len(orph["mention_only"]),
        dead_count=len(orph["dead"]),
        orphan_count=orph_n,
        # 只列前 30：这份读数是给人看的清单，不是要一口气归档 300 个文件
        orphans=(orph["dead"] + orph["mention_only"])[:30],
        note=("orphan = 没有任何**静态** import 引用；仍可能被动态导入、"
              "Blender 菜单或外部脚本调用，归档前必须逐个确认"),
    )


def render(r):
    L = r["layout"]
    lines = [f"目录读数：根目录 {L['entries']} 条目 = {L['flat_files']} 文件"
             f"（其中 .py {L['flat_py']}）+ {L['dirs']} 目录；全仓扫了 {r['scanned_py']} 个 .py"]
    if r["name_split"]:
        lines.append("命名分裂（单复数并存）：")
        for s in r["name_split"]:
            big = "复数更大" if s["plural_py"] > s["single_py"] else "单数更大"
            lines.append(f"  {s['single']}/（{s['single_py']} py） vs {s['plural']}/（{s['plural_py']} py）→ {big}")
    else:
        lines.append("命名分裂：无")
    lines.append(f"规范脚本存活判定：{r['live_files']} 个有 import/带引号引用；"
                 f"{r['mention_only_count']} 个只在裸文本里出现（疑似死文件）；"
                 f"{r['dead_count']} 个完全无引用")
    for o in r["orphans"][:10]:
        lines.append(f"  {o['file']}  {o['bytes']/1024:.1f}KB")
    if r["orphan_count"] > 10:
        lines.append(f"  …共 {r['orphan_count']} 个")
    lines.append("注意：" + r["note"])
    return "\n".join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    r = report()
    if "--json" in argv:
        i = argv.index("--json")
        if i + 1 < len(argv):
            write_json(Path(argv[i + 1]), r, indent=1)
            print(f"写入 {argv[i + 1]}")
            return 0
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return 0
    print(render(r))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
