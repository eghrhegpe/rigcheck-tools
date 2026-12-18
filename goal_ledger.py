# -*- coding: utf-8 -*-
"""goal_ledger.py — 目标交接账：切目标前用机器验，而不是靠记得。

每个目标登记三样东西（goals.json）：

    files     这个目标动过的文件（改没改完，看它们）
    evidence  收口时的提交（证据还在 HEAD 历史里才算数）
    tests     收口测试（别人接手前必须还过）

check(name) 静态验：未提交改动 / 证据提交失联 / 未登记目标。
switch(src, dst) 在 check(src) 基础上真跑 src 的测试——**不过就拦**。

设计取向：不猜、不放宽。查不到 git、读不到 goals.json 一律抛，不返回"大概没事"。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import read_json  # noqa: E402

import json
import subprocess
from pathlib import Path

DEFAULT = "goals.json"


def load(path=None, root=".") -> dict:
    p = Path(path) if path else Path(root) / DEFAULT
    return read_json(p)


def _goal(name, path=None, root=".") -> dict:
    g = load(path, root).get("goals") or {}
    if name not in g:
        raise KeyError("目标未登记：%s（现有 %s）" % (name, ", ".join(sorted(g))))
    return dict(g[name], name=name)


def _git(root, *args, timeout=60):
    return subprocess.run(["git", *args], cwd=str(root), capture_output=True,
                          text=True, timeout=timeout)


def dirty(scope, root=".") -> list:
    r = _git(root, "status", "--porcelain", "--", *scope)
    if r.returncode != 0:
        raise RuntimeError("git status 失败：%s" % (r.stderr or r.stdout).strip()[:200])
    return [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]


def evidence_state(commit, root=".") -> str:
    """ok / missing（对象不在本地，典型是浅克隆）/ not_ancestor。"""
    if _git(root, "cat-file", "-e", str(commit) + "^{commit}").returncode != 0:
        return "missing"
    r = _git(root, "merge-base", "--is-ancestor", str(commit), "HEAD")
    return "ok" if r.returncode == 0 else "not_ancestor"


def evidence_ok(commit, root=".") -> bool:
    return evidence_state(commit, root) == "ok"


def run_tests(cmd, root=".", timeout=1800) -> tuple:
    r = subprocess.run(list(cmd), cwd=str(root), capture_output=True, text=True,
                       timeout=timeout)
    tail = ((r.stdout or "") + (r.stderr or "")).strip().splitlines()[-3:]
    return r.returncode == 0, " | ".join(tail)


def check(name, path=None, root=".") -> dict:
    g = _goal(name, path, root)
    problems = []
    if g.get("files"):
        d = dirty(g["files"], root)
        if d:
            problems.append({"kind": "uncommitted", "detail": d[:6]})
    if g.get("evidence"):
        st = evidence_state(g["evidence"], root)
        if st != "ok":
            problems.append({"kind": "evidence", "state": st,
                             "detail": g["evidence"][:10],
                             "hint": "对象不在本地=浅克隆？checkout 需 fetch-depth: 0" if st == "missing" else
                                     "证据提交不在 HEAD 历史（分支换了或被重写）"})
    return {"goal": name, "ok": not problems, "problems": problems}


def check_all(path=None, root=".") -> dict:
    """全部目标一次验：CI 用。未开工（无 files 且无 evidence）只登记不判红。"""
    goals = (load(path, root).get("goals") or {})
    blocked, pending, ok = [], [], []
    for name in sorted(goals):
        g = goals[name] or {}
        if not (g.get("files") or g.get("evidence")):
            pending.append(name)
            continue
        r = check(name, path, root)
        (ok if r["ok"] else blocked).append(name if r["ok"] else r)
    return {"ok": not blocked, "ok_goals": ok, "blocked": blocked, "pending": pending}


def overlaps(path=None, root=".") -> list:
    """目标间共享文件：两个目标动同一文件 = 交接时最容易互相踩的地方。"""
    goals = (load(path, root).get("goals") or {})
    names = sorted(goals)
    out = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            shared = sorted(set(goals[a].get("files") or []) & set(goals[b].get("files") or []))
            if shared:
                out.append({"a": a, "b": b, "shared": shared})
    return out


def switch(src, dst, root=".", path=None, timeout=1800) -> dict:
    _goal(dst, path, root)          # 目标未登记直接炸，别切到虚空
    base = check(src, path, root)
    problems = list(base["problems"])
    g = _goal(src, path, root)
    if g.get("tests"):
        ok, tail = run_tests(g["tests"], root, timeout)
        if not ok:
            problems.append({"kind": "tests", "detail": tail})
    return {"ok": not problems, "from": src, "to": dst, "blocked_by": problems}


def main(argv=None) -> int:
    import argparse, json as _j
    ap = argparse.ArgumentParser(prog="goal_ledger.py", description="目标交接账")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check"); c.add_argument("goal", nargs="?", default="all")
    s = sub.add_parser("switch"); s.add_argument("src"); s.add_argument("dst")
    sub.add_parser("list")
    sub.add_parser("overlaps")
    a = ap.parse_args(argv)
    if a.cmd == "list":
        for k, v in sorted((load().get("goals") or {}).items()):
            print("%-4s %-28s %s" % (k, v.get("title", ""), (v.get("evidence") or "")[:10]))
        return 0
    if a.cmd == "overlaps":
        print(_j.dumps(overlaps(), ensure_ascii=False, indent=1)); return 0
    if a.cmd == "check":
        r = check_all() if a.goal == "all" else check(a.goal)
        print(_j.dumps(r, ensure_ascii=False, indent=1)); return 0 if r["ok"] else 1
    r = switch(a.src, a.dst); print(_j.dumps(r, ensure_ascii=False, indent=1))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    raise SystemExit(main())
