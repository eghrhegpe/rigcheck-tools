# -*- coding: utf-8 -*-
"""infrastructure/registry/provenance.py — 读数从哪棵树来的？（账本工具的证据前缀）

2026-12-20 从 diagnostics/probes/provenance.py 上移到 infrastructure/registry（唯一实现）：
它是账本/门禁的读数门牌，被 infrastructure 的 ci/docs/registry/reports 多处用，属于基础设施
而不是实验探针；diagnostics/probes/provenance.py 保留原路径兼容转发。

为什么要有这个：
    2026-12-13 CI 连红三次，本地三次全绿。查下去不是判据写错，
    是那 5 条负控 / 基线从没进 HEAD：并发会话用自己那份陈旧 index 做了
    commit-tree，把我 staged 的 blob 换成了旧内容。`git diff --cached` 当时是绿的，
    `git log` 也有提交，只有 `git show <commit>:<path>` 才看得见。

    同一个读数「30/46 = 65.2%」在工作树里和在提交树里长得一模一样。
    所以判据账本必须自报门牌：这份数，是从 HEAD 读的，还是只在本机成立。

六态（宁可多分一态，不要含糊）：
    commit-backed     HEAD 与工作树同一 blob —— 读数可被当作已入库
    worktree-differs  HEAD 有、盘上也有，但内容不同 —— 改了没提交 / 被旧快照写回
    worktree-absent   HEAD 有、盘上没有 —— 文件被删
    untracked         HEAD 没有、盘上有 —— 新文件没 add
    absent            两边都没有
    not-a-repo        这里不是 git 仓库（只读发布包、tarball 解压）—— 无法判定，不判红

CI 口径：CI 的工作树必须等于检出的那个提交，所以非 commit-backed 一律 rc=2；
本地改动是合法的日常，只 warn，不阻断。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.abspath(__file__)))  # noqa: E402
from proc_io import git_text, git_bytes, git_argv  # noqa: E402


import os
import subprocess
from pathlib import Path

BLOCKING = ("worktree-differs", "worktree-absent", "untracked", "absent")


def _git(root: Path, *args: str) -> str | None:
    """rc≠0 / 起不来 / 超时一律 None；`default=None` 就是「读不到要能分辨」的口径。"""
    return git_text(root, *args, timeout=30)


def probe(path: str | Path, root: str | Path | None = None) -> dict:
    """→ {state, verdict, head_blob, work_blob, rel, top}。永不抛异常。"""
    p = Path(path)
    if not p.is_absolute():
        p = Path(root or Path.cwd()) / p
    top = _git(p.parent if root is None else Path(root), "rev-parse", "--show-toplevel")
    if not top:
        return {"state": "not-a-repo", "verdict": "unknown",
                "head_blob": None, "work_blob": None,
                "rel": str(p), "top": None}
    try:
        rel = p.resolve().relative_to(Path(top).resolve()).as_posix()
    except ValueError:                      # 文件在仓库外
        return {"state": "not-a-repo", "verdict": "unknown",
                "head_blob": None, "work_blob": None,
                "rel": str(p), "top": top}

    head = _git(Path(top), "rev-parse", "--verify", f"HEAD:{rel}")
    work = _git(Path(top), "hash-object", "--", str(p)) if p.is_file() else None
    head = head[:8] if head else None
    work = work[:8] if work else None

    if head and work:
        state = "commit-backed" if head == work else "worktree-differs"
    elif head:
        state = "worktree-absent"
    elif work:
        state = "untracked"
    else:
        state = "absent"
    verdict = "ok" if state == "commit-backed" else "warn"
    return {"state": state, "verdict": verdict,
            "head_blob": head, "work_blob": work, "rel": rel, "top": top}


def count(root, pathspec: str = "*.py") -> dict:
    """一个 pathspec 的扫描面成分：tracked / untracked / dirty。

    给「读工作树的读数」用：fast 层扫 `ls-files` ∪ `ls-files -o`，
    CI 检出后后者恒空，于是本地多出来的件会让同一读数在两边不同。
    非 git 树返回 ok=False，调用方须降级为「无法判定」，不许冒充 0。
    """
    def _ls(*args):
        raw = git_bytes(root, *args, timeout=60)
        return None if raw is None else [x.decode("utf-8", "replace")
                                         for x in raw.split(b"\0") if x]

    if _ls("rev-parse", "--show-toplevel") is None:
        return {"ok": False, "why": "不是 git 仓库（读数来源无法判定）",
                "pathspec": pathspec}
    return {"ok": True, "pathspec": pathspec,
            "tracked": len(_ls("ls-files", "-z", "--", pathspec) or []),
            "untracked": len(_ls("ls-files", "-o", "--exclude-standard", "-z", "--", pathspec) or []),
            "dirty": len(_ls("diff", "--name-only", "-z", "HEAD", "--", pathspec) or [])}


def count_label(r: dict, what: str = "") -> str:
    """一行门牌；non-zero 未入库件时明说。"""
    head = "读数门牌" + (f"({what})" if what else "")
    if not r.get("ok"):
        return f"{head}：" + str(r.get("why") or "无法判定")
    s = f"{head}：tracked {r['tracked']} / untracked {r['untracked']} / dirty {r['dirty']}"
    n = r["untracked"] + r["dirty"]
    if n:
        s += f" —— 本机读数含 {n} 个未入库件（CI 检出后不会有）"
    return s


def strict_rc(state: str, ci: bool | None = None) -> int:
    """CI 里非 commit-backed 一律 2；本地永不阻断；非 git 树不判。"""
    if ci is None:
        ci = os.environ.get("CI", "").lower() in ("1", "true", "yes")
    if not ci or state == "not-a-repo":
        return 0
    return 2 if state in BLOCKING else 0


def label(rel: str, r: dict) -> str:
    """一行证据串：状态 + 两侧短 sha，非入库时明说。"""
    h = r.get("head_blob") or "-"
    w = r.get("work_blob") or "-"
    s = f"{rel}  {r['state']}  head={h}  work={w}"
    if r.get("state") not in ("commit-backed", "not-a-repo"):
        s += "  ← 这份读数还没进库（远端只认 commit 里的数）"
    return s


def report(paths, root=None, ci=None, out=print) -> int:
    """把若干账本文件的来源打出来；返回 strict_rc 的最大值。"""
    rc = 0
    for path in paths:
        r = probe(path, root=root)
        name = str(path)
        if root is not None:
            try:
                name = Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
            except ValueError:
                name = str(path)      # 不在 root 内：显示绝对路径，不是错误
        print_label = label(name, r)
        out("  · " + print_label)
        rc = max(rc, strict_rc(r["state"], ci))
    return rc


if __name__ == "__main__":
    import sys
    sys.exit(report(sys.argv[1:]))
