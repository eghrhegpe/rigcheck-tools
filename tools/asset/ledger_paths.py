#!/usr/bin/env python3
"""tools/asset/ledger_paths.py — 台账里的 `file` 字段必须指向提交树里真实存在的文件。

为什么是闸：分层搬家把 `glb_probe.py` 挪到 `tools/glb/glb_probe.py`，但 `rigcheck_tools.TOOLS`
的 `file` 还写着旧路径。后果不是"少一条登记"，而是**生成物跟着错**：
`run.py table` 按登记表吐 `docs/016 tool-index`，于是文档里重新长出 `glb_probe.py` 这种裸名，
docs 指针闸刚修完又红——治标不治本。真源是登记表，先把 48 处旧路径对齐。

用法（在 _rigcheck 里跑）：
    python3 tools/asset/ledger_paths.py --check     # 只报：几条登记指向不存在的文件
    python3 tools/asset/ledger_paths.py --write     # 按同名文件在树里的唯一位置改 `file`
"""
# path bootstrap: repo root + script dir (moved into tools/asset)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import re
import subprocess
import sys
from pathlib import Path

from proc_io import run_capture, git_argv  # noqa: E402

HERE = TOOL_REPO_ROOT
LEDGER_FILES = ("rigcheck_tools.py", "infrastructure/registry/ledger_appended.py")


def tree_paths(root: Path = HERE) -> dict:
    """→ {相对路径: True}，按提交树。"""
    try:
        out = run_capture(git_argv(str(root), "ls-tree", "-r", "--name-only", "HEAD"),
                          text=False, check=True).stdout.decode("utf-8", "replace")
    except (OSError, subprocess.SubprocessError):
        return {}
    return {n: True for n in out.splitlines()}


def moved_index(paths: dict) -> dict:
    """→ {basename: 唯一路径}，只收唯一的（多处同名交给人/dup_gate）。"""
    by = {}
    dup = set()
    for p in paths:
        base = p.rsplit("/", 1)[-1]
        if base in by:
            dup.add(base)
        else:
            by[base] = p
    return {k: v for k, v in by.items() if k not in dup}


def stale(tools: dict, paths: dict, root: Path = HERE) -> list:
    """→ [(key, 旧 file)]：登记路径既不在提交树、也不在盘上。

    「在盘不在树」不算错：兄弟会话搬完还没提交时整棵树都在漂，这时候判红只会逼人 SKIP。
    判据要的是「这条登记到底指向一个真实文件吗」，两个来源有一个成立就成立。
    """
    out = []
    for k, v in tools.items():
        f = v.get("file")
        if not f or f in paths:
            continue
        if (Path(root) / f).exists():
            continue
        out.append((k, f))
    return out


def suggestion(old: str, paths: dict, moved: dict) -> str | None:
    base = old.rsplit("/", 1)[-1]
    if old in paths:
        return old
    return moved.get(base)


def patch_text(text: str, key: str, old: str, new: str) -> str:
    """把 `"key": {…"file": "old"}` 或 `T["key"] = {…"file": "old"}` 里的 old 换掉。

    只在 key 之后 400 字符内找第一个 `"file": "old"`，不跨条目误伤。
    """
    for head in (rf'"{re.escape(key)}"\s*:\s*\{{', rf'T\["{re.escape(key)}"\]\s*=\s*\{{'):
        for m in re.finditer(head, text):
            seg = text[m.end():m.end() + 400]
            fm = re.search(rf'"file":\s*"{re.escape(old)}"', seg)
            if fm:
                a = m.end() + fm.start()
                b = m.end() + fm.end()
                return text[:a] + f'"file": "{new}"' + text[b:]
    return text


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    root = Path(argv[0]) if argv and not argv[0].startswith("-") else HERE
    import rigcheck_tools as RT
    paths = tree_paths(root)
    moved = moved_index(paths)
    bad = stale(RT.TOOLS, paths, root)
    if "--write" in argv:
        fixed, manual = 0, []
        texts = {f: (root / f).read_text(encoding="utf-8") for f in LEDGER_FILES
                 if (root / f).is_file()}
        for key, old in bad:
            new = suggestion(old, paths, moved)
            if not new or new == old:
                manual.append((key, old))
                continue
            for f in list(texts):
                before = texts[f]
                texts[f] = patch_text(before, key, old, new)
                if texts[f] != before:
                    fixed += 1
                    break
        for f, body in texts.items():
            (root / f).write_text(body, encoding="utf-8")
        print("台账路径：改 %d 条；无法自动判定 %d 条%s"
              % (fixed, len(manual), ("：" + str(manual[:5])) if manual else ""))
        return 0
    print("台账路径：%d 条登记指向提交树里不存在的文件%s"
          % (len(bad), ("（例：" + str(bad[:3]) + "）") if bad else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
