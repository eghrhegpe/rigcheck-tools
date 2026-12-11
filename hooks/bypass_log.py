#!/usr/bin/env python
"""bypass_log.py — 提交闸的"后门留痕"（ADR-009 §二十.226）

两个后门：`SKIP_PRECOMMIT=1`（本项目自设）与 `git commit --no-verify`（git 自带，拦不住）。
拦不住不等于看不见：
  * `pre`  ：每次 pre-commit 都跑。SKIP_PRECOMMIT=1 时追加一行 SKIP 记录；
             否则只写一个 marker（当前 HEAD sha + 时间），表明"这次提交闸真的跑过"。
  * `post` ：post-commit 跑。把新 HEAD 的父提交与 marker 里的 sha 对上，且时间窗内 → 判定闸跑过，不写；
             对不上/超窗/无 marker → 追加一行 BYPASS 记录（--no-verify 或 hooksPath 没生效）。

日志格式沿用既有 `precommit_skips.log` 的行式：
    SKIP_PRECOMMIT=1 <仓> <提交标题> <ISO8601> staged=<n>
    BYPASS <仓> <提交标题> <ISO8601> <无 pre-commit 记录的推断原因>
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

WINDOW = 600   # 秒：pre-commit 到 post-commit 的正常耗时上限


def _git(root, *args):
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True)
    return (r.returncode, r.stdout.strip())


def _git_dir(root):
    _, d = _git(root, "rev-parse", "--git-common-dir")
    return d if os.path.isabs(d) else os.path.join(root, d)


def _marker_path(root):
    return os.path.join(_git_dir(root), "precommit_marker.json")


def _now():
    return datetime.now(timezone.utc).astimezone()


def _subject(root):
    """取本次提交的标题。pre-commit 阶段 git 已写好 COMMIT_EDITMSG。"""
    p = os.path.join(_git_dir(root), "COMMIT_EDITMSG")
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.strip() and not line.startswith("#"):
                    return line.strip()[:80]
    except OSError:
        pass
    return "(no-msg)"


def _append(log, line):
    os.makedirs(os.path.dirname(log) or ".", exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def do_pre(root, log):
    """只写 marker。**不写日志**：pre-commit 时刻 COMMIT_EDITMSG 里还是上一笔提交的消息
    （实测：第二次提交 `-m 新消息`，钩子里读到的仍是 `init`），标题只有提交后 HEAD 才准。
    """
    code, head = _git(root, "rev-parse", "HEAD")
    if code != 0:                       # 空仓 unborn 分支：rev-parse 会打出字面量 "HEAD" 且 rc=128
        head = ""
    _, staged = _git(root, "diff", "--cached", "--name-only")
    n = len([x for x in staged.splitlines() if x.strip()])
    json.dump({"head": head, "ts": _now().timestamp(),
               "skip": os.environ.get("SKIP_PRECOMMIT", "0") == "1", "staged": n},
              open(_marker_path(root), "w", encoding="utf-8"))
    return 0


def do_post(root, log):
    mp = _marker_path(root)
    code, head = _git(root, "rev-parse", "HEAD")
    if code != 0:
        return 0
    pcode, parent = _git(root, "rev-parse", "HEAD^")
    if pcode != 0:                       # 根提交没有父
        parent = ""
    marker = None
    try:
        marker = json.load(open(mp, encoding="utf-8"))
    except (OSError, ValueError):
        pass
    ran = bool(marker) and marker.get("head") == parent and \
        (_now().timestamp() - float(marker.get("ts", 0))) <= WINDOW
    repo = os.path.basename(root.rstrip("/")) or root
    _, subject = _git(root, "log", "-1", "--pretty=%s")
    subject = (subject or "(no-msg)")[:80]
    ts = _now().isoformat(timespec="seconds")
    if ran:
        if marker.get("skip"):
            _append(log, f"SKIP_PRECOMMIT=1 {repo} {subject} {ts} staged={marker.get('staged', 0)}")
        return 0
    why = "无 pre-commit marker（hooksPath 未生效/从没跑过闸）" if not marker else \
        "本次提交无 pre-commit 记录（--no-verify / hook 未生效 / 并发提交）"
    _append(log, f"BYPASS {repo} {subject} {ts} {why}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("phase", choices=["pre", "post"])
    ap.add_argument("--root", required=True)
    ap.add_argument("--log", required=True)
    a = ap.parse_args(argv)
    return do_pre(a.root, a.log) if a.phase == "pre" else do_post(a.root, a.log)


if __name__ == "__main__":
    sys.exit(main())
