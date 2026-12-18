#!/usr/bin/env python
"""bypass_log.py — 提交闸的"后门留痕"（ADR-009 §二十.226）

两个后门：`SKIP_PRECOMMIT=1`（本项目自设）与 `git commit --no-verify`（git 自带，拦不住）。
拦不住不等于看不见：工具仓 pre-commit 通过后写入一次性回执；
post-commit 以同一次 Git 调用、工作树、索引树和提交父链核对。普通提交、
amend（包括根提交）与真正未验证的提交分开记。旧主仓钩子可继续调用无会话的兼容入口。

日志格式沿用既有 `precommit_skips.log` 的行式：
    SKIP_PRECOMMIT=1 <仓> <提交标题> <ISO8601> staged=<n>
    GATE-OFF <VAR>=<值> <仓> <提交标题> <ISO8601> gate=<闸名> staged=<n>
    BYPASS <仓> <提交标题> <ISO8601> <无 pre-commit 记录的推断原因>

`SKIP_PRECOMMIT=1` 的行格式**不变**（历史日志要能连着读）；其余「默认是拦、被显式关掉」的
入口各记一行 `GATE-OFF`，写清变量名与值，便于区分「人为跳过」与「测试环境关掉」。
默认就不拦的闸（TEST_GATE / SMOKE_GATE / TABLE_GATE / INVENTORY_GATE / THRESHOLD_GATE
默认 0）不在表里：记它们等于每次提交都写噪音，且「显式设为 0」与「没设」不可区分。

**留痕不是许可**：日志只证明"有人关过闸"，CI 仍要对提交树独立判一次。
"""
from __future__ import annotations

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402

import argparse
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

WINDOW = 600   # 秒：pre-commit 到 post-commit 的正常耗时上限

# 关闭闸门的入口表：只收「默认是拦」的那些。键是环境变量，值是 (关闭值, 闸名)。
GATE_OFF = {
    "SKIP_PRECOMMIT": ("1", "pre-commit（整条）"),
    "PRECOMMIT_GATE": ("off", "pre-commit（整条）"),
    "UF_GATE": ("0", "uf-ledger 台账闸"),
    "TERM_GATE": ("off", "term-lint 术语歧义闸"),
    "CLAIMS_GATE": ("off", "claims 结论台账闸"),
    "TEST_GATE": ("0", "testrun 定向测试闸"),
    "TABLE_GATE": ("0", "table 生成块新鲜度闸"),
    "INVENTORY_GATE": ("0", "inventory 新脚本收编闸"),
    "THRESHOLD_GATE": ("0", "thresholds 阈值散落闸"),
}


def _gate_offs():
    """本次提交里被显式关掉的闸。返回 [{var, value, gate}]，按 GATE_OFF 声明序。"""
    out = []
    for var, (off, gate) in GATE_OFF.items():
        val = os.environ.get(var)
        if val is not None and val.strip().lower() == off:
            out.append({"var": var, "value": val, "gate": gate})
    return out


def _git(root, *args):
    # encoding/errors 显式钉死：Windows 中文默认 GBK，git 输出 UTF-8 路径时
    # text=True 会按 GBK 解码，遇非法序列抛 UnicodeDecodeError（2026-12-18 主仓
    # pre-commit 实测崩溃根因）。git 一律输出 UTF-8，这里按 UTF-8 读 + replace 兜底。
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True,
                        encoding="utf-8", errors="replace")
    return (r.returncode, (r.stdout or "").strip())


def _windows_git_session():
    """Return the PID of the git.exe ancestor running this hook.

    Git for Windows starts pre-commit and post-commit through separate sh
    processes whose $PPID is 1, but both descend from the same git.exe. Using
    that PID as the session distinguishes one commit invocation from the next.
    """
    if os.name != "nt":
        return ""
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    snapshot = kernel32.CreateToolhelp32Snapshot(0x2, 0)
    if snapshot == wintypes.HANDLE(-1).value:
        return ""
    parents = {}
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = kernel32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            parents[entry.th32ProcessID] = (
                entry.th32ParentProcessID, entry.szExeFile.lower())
            ok = kernel32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snapshot)

    pid = os.getpid()
    seen = set()
    while pid and pid not in seen:
        seen.add(pid)
        found = parents.get(pid)
        if not found:
            break
        parent_pid, name = found
        if name == "git.exe":
            return str(pid)
        pid = parent_pid
    return ""


def _git_dir(root):
    code, gitdir = _git(root, "rev-parse", "--absolute-git-dir")
    if code:
        raise ValueError("cannot locate the worktree Git directory")
    return gitdir


def _marker_path(root, session=""):
    return os.path.join(_git_dir(root), f"precommit_marker.{session}.json" if session else "precommit_marker.json")


def _now():
    return datetime.now(timezone.utc).astimezone()


def _append(log, line):
    os.makedirs(os.path.dirname(log) or ".", exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def _parents(root, rev):
    if not rev:
        return []
    rc, out = _git(root, "show", "-s", "--format=%P", rev)
    return out.split() if not rc else None


def do_pre(root, log, session=""):
    """Record the checked index tree after the gates finish."""
    code, head = _git(root, "rev-parse", "--verify", "HEAD")
    if code:
        head = ""
    rc, tree = _git(root, "write-tree")
    parents = _parents(root, head)
    if rc or parents is None:
        return 1
    _, staged = _git(root, "diff", "--cached", "--name-only")
    offs = _gate_offs()
    path = _marker_path(root, session)
    gitdir = os.path.dirname(path)
    now = _now().timestamp()
    # Aborted Git commands have no post-commit event. Prune only expired
    # receipts belonging to this worktree, not sibling worktrees.
    for name in os.listdir(gitdir):
        if name.startswith("precommit_marker.") and name.endswith(".json"):
            old = os.path.join(gitdir, name)
            try:
                if now - os.stat(old).st_mtime > WINDOW:
                    os.unlink(old)
            except FileNotFoundError:
                continue
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=gitdir, delete=False) as fp:
        json.dump(dict(head=head, parents=parents, tree=tree, ts=now, session=session,
                       gate_off=offs, staged=len(staged.splitlines())), fp)
    os.replace(fp.name, path)
    return 0


def _consume_marker(path):
    # Rename claims the receipt exactly once even if post callbacks race.
    # mkstemp reserves a unique name for the atomic rename on POSIX/Windows.
    fd, claimed = tempfile.mkstemp(dir=os.path.dirname(path))
    os.close(fd)
    try:
        os.replace(path, claimed)
        val = read_json(claimed)
        return val if isinstance(val, dict) else None
    except (OSError, ValueError):
        return None
    finally:
        os.unlink(claimed)


def do_post(root, log, session=""):
    code, head = _git(root, "rev-parse", "--verify", "HEAD")
    if code:
        return 0
    marker = _consume_marker(_marker_path(root, session))
    if marker is None and session:
        # The independently versioned main repo still calls the legacy
        # pre API. Never borrow an unrelated nonempty session receipt.
        marker = _consume_marker(_marker_path(root))
    new_parents = _parents(root, head)
    tc, tree = _git(root, "rev-parse", "HEAD^{tree}")
    ran = False
    if marker and not tc and new_parents is not None:
        old = marker.get("head")
        elapsed = _now().timestamp() - float(marker.get("ts", 0))
        ordinary = (new_parents[:1] == [old]) if old else not new_parents
        amended = bool(old) and new_parents == marker.get("parents")
        ran = (marker.get("session") in ("", session) and 0 <= elapsed <= WINDOW
               and marker.get("tree") == tree and (ordinary or amended))
    repo = os.path.basename(root.rstrip("/")) or root
    _, subject = _git(root, "log", "-1", "--pretty=%s")
    subject = (subject or "(no-msg)")[:80]
    ts = _now().isoformat(timespec="seconds")
    if ran:
        offs = marker.get("gate_off") or (
            [{"var": "SKIP_PRECOMMIT", "value": "1", "gate": "pre-commit（整条）"}]
            if marker.get("skip") else [])          # 兼容旧 marker：只有 skip 布尔
        for o in offs:
            if o["var"] == "SKIP_PRECOMMIT":
                # 老格式不动：历史日志要能连着读
                _append(log, f"SKIP_PRECOMMIT=1 {repo} {subject} {ts} staged={marker.get('staged', 0)}")
            else:
                _append(log, f"GATE-OFF {o['var']}={o['value']} {repo} {subject} {ts} "
                             f"gate={o['gate']} staged={marker.get('staged', 0)}")
        return 0
    why = "无 pre-commit 记录（--no-verify / 钩子缺失或未通过）" if not marker else \
        "本次提交无 pre-commit 记录（--no-verify / hook 未生效 / 并发提交）"
    _append(log, f"BYPASS {repo} {subject} {ts} {why}")
    return 0


def do_prepush(root, log):
    """SKIP_PREPUSH=1：pre-push 整条被显式跳过，直接记一行（push 没有「提交后回查」点）。

    2026-12-17 修：钩子一直调 `bypass_log.py prepush`，但 argparse 只认 pre/post →
    rc=2 被 `>/dev/null` 吞掉，所谓「会记入 precommit_skips.log」从来没写成过。
    """
    repo = os.path.basename(root.rstrip("/")) or root
    _, subject = _git(root, "log", "-1", "--pretty=%s")
    subject = (subject or "(no-msg)")[:80]
    ts = _now().isoformat(timespec="seconds")
    _append(log, f"SKIP_PREPUSH=1 {repo} {subject} {ts}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=["pre", "post", "prepush"])
    ap.add_argument("--root", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--session", default="")
    a = ap.parse_args(argv)
    if os.name == "nt" and a.session in ("", "1"):
        a.session = _windows_git_session() or a.session
    if a.session and not (a.session.isascii() and a.session.isdigit()):
        ap.error("session must be the Git process ID")
    if a.phase == "prepush":
        return do_prepush(a.root, a.log)
    return do_pre(a.root, a.log, a.session) if a.phase == "pre" else do_post(a.root, a.log, a.session)


if __name__ == "__main__":
    sys.exit(main())
