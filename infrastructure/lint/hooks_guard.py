#!/usr/bin/env python
"""hooks_guard.py — 六仓 pre-commit 闸到底生效没有（ADR-009 §二十.224）

`core.hooksPath` 是**本地配置、不进 git**，所以「hook 进库了」不等于「克隆后就生效」。
本模块只做一件事：把"版本化 hook 存在 / 执行位 / hooksPath 指向 / 最终生效来源"四件事读成一个状态，
并可选 `--fix` 把 hooksPath 设成 `.githooks`。

状态口径（按严重度）：
    VERSIONED_OK             .githooks/pre-commit 可执行，且 core.hooksPath=.githooks
    VERSIONED_NOT_CONFIGURED 版本化 hook 在库，但 hooksPath 没指过去  → FAIL（可 --fix）
    VERSIONED_NOT_EXECUTABLE 版本化 hook 在库但丢了执行位（Windows 检出常见） → FAIL（可 --fix chmod）
    LOCAL_ONLY               只有 .git/hooks/pre-commit（本地手装，克隆即失效） → WARN
    NONE                     两个都没有 → WARN（该仓目前没有闸）

退码：有 FAIL → 1。WARN 不影响退码（否则"没闸的仓"会让每次体检都红，久了就被忽略）。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.abspath(__file__)))  # noqa: E402
from proc_io import git_status, git_argv  # noqa: E402
from paths_hash import ASSETS_DIRNAME, BINDING_DIRNAME, DIST_DIRNAME, LOGICAL_TOOL_PREFIX  # noqa: E402


import os

REPO_NAMES = ["", ASSETS_DIRNAME, DIST_DIRNAME, BINDING_DIRNAME, LOGICAL_TOOL_PREFIX]
VERSIONED = ".githooks"
FAIL_STATES = {"VERSIONED_NOT_CONFIGURED", "VERSIONED_NOT_EXECUTABLE"}


def _git(path, *args):
    return git_status(path, *args)


def status(path):
    """单仓状态 → dict。path 不存在或不是 git 仓时 state=NOT_A_REPO。"""
    d = {"path": path, "name": os.path.basename(path.rstrip("/")) or path,
         "state": "NOT_A_REPO", "hooks_path": "", "why": ""}
    if not os.path.isdir(path):
        d["why"] = "目录不存在"
        return d
    rc, _ = _git(path, "rev-parse", "--git-dir")
    if rc != 0:
        d["why"] = "不是 git 仓"
        return d
    _, hp = _git(path, "config", "--get", "core.hooksPath")
    d["hooks_path"] = hp
    vhook = os.path.join(path, VERSIONED, "pre-commit")
    lhook = os.path.join(path, ".git", "hooks", "pre-commit")
    has_v, has_l = os.path.exists(vhook), os.path.exists(lhook)
    vexec = has_v and os.access(vhook, os.X_OK)
    configured = hp.replace("./", "").rstrip("/") == VERSIONED
    if has_v and configured and vexec:
        d["state"], d["why"] = "VERSIONED_OK", "版本化 hook 生效"
    elif has_v and configured and not vexec:
        d["state"], d["why"] = "VERSIONED_NOT_EXECUTABLE", "版本化 hook 缺执行位"
    elif has_v:
        d["state"], d["why"] = "VERSIONED_NOT_CONFIGURED", f"hooksPath={hp or '(未设)'} 未指向 {VERSIONED}"
    elif has_l:
        d["state"], d["why"] = "LOCAL_ONLY", "只有 .git/hooks（克隆即失效）"
    else:
        d["state"], d["why"] = "NONE", "无 pre-commit"
    d["versioned_hook"] = has_v
    d["local_hook"] = has_l
    # post-commit 只影响"绕过是否留痕"，不影响闸本身：有 pre 没 post 仍是 OK，但要说清代价
    d["post_hook"] = os.path.exists(os.path.join(path, VERSIONED, "post-commit")) or \
        os.path.exists(os.path.join(path, ".git", "hooks", "post-commit"))
    if d["state"] == "VERSIONED_OK" and not d["post_hook"]:
        d["why"] += "（无 post-commit：--no-verify 绕过不留痕）"
    return d


def fix(d):
    """把 VERSIONED_* 状态修到 VERSIONED_OK；返回是否做了改动。"""
    if d["state"] not in FAIL_STATES:
        return False
    path = d["path"]
    if d["state"] == "VERSIONED_NOT_CONFIGURED":
        _git(path, "config", "core.hooksPath", VERSIONED)
    hook = os.path.join(path, VERSIONED, "pre-commit")
    if os.path.exists(hook) and not os.access(hook, os.X_OK):
        os.chmod(hook, 0o755)
    return True


def survey(root, names=None, do_fix=False):
    out = []
    for n in (names or REPO_NAMES):
        p = os.path.join(root, n) if n else root
        d = status(p)
        if do_fix and d["state"] in FAIL_STATES:
            fix(d)
            d = status(p)                       # 修完重读，别报修前的状态当结论
            d["fixed"] = True
        d["name"] = n or "(主仓)"
        out.append(d)
    return out


def nudge(root, names=None):
    """首次运行引导：只报 FAIL 态的仓（未配置/缺执行位）。全 OK 时**零输出**。

    为什么不把 WARN 也报出来：`NONE`（dist/binding）是既定事实、`LOCAL_ONLY` 不是 --fix 能修的，
    每次命令都念一遍就变成噪声，念久了大家就学会无视它——那比不提示更坏。
    """
    bad = []
    for n in (names or REPO_NAMES):
        d = status(os.path.join(root, n) if n else root)
        if d["state"] in FAIL_STATES:
            bad.append(n or "(主仓)")
    return bad


def report(rows, stream=None):
    import sys
    f = stream or sys.stdout
    for d in rows:
        mark = "FAIL" if d["state"] in FAIL_STATES else ("WARN" if d["state"] in ("LOCAL_ONLY", "NONE") else "OK  ")
        print(f"  {mark} {d['name']:<18} {d['state']:<26} {d['why']}", file=f)
    return 1 if any(d["state"] in FAIL_STATES for d in rows) else 0
