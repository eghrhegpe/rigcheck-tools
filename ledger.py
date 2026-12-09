# -*- coding: utf-8 -*-
"""ledger.py — 账仓（`_rigcheck/reports`）的健康读数：脏件、已跟踪却不在盘的件、未跟踪件。

为什么需要它（D11，2026-12-09）：账仓是独立 git 仓、没有 pre-commit，产出线又每跑一次
体检/渲染就往里写一堆 json。结果是两个病并存：
  ① **料没了、账还记着**：`git ls-files --deleted` 有件（2026-12-09 实测 14 件），
     文档按 `_rigcheck/reports/x.json` 引证时点不开 → 复核链断（docs/219 账/料判据）；
  ② **账不可读**：未提交几百件混在一起（实测 318），谁都不知道哪件是这批产出的、
     哪件是半年前的 WIP——「最近的读数」与「库里的读数」不再是同一份。
本脚本只做读数与判词，不替人做提交：账怎么分批、哪些该 `git rm --cached`，由人拍。

判词（只读，不写盘）：
  · `已跟踪但不在盘` > 0 → **红**（账在说谎：引证点不开）
  · 脏件 >= 150 → 黄（产出节奏正常时会到这，但该定期收口）
  · 脏件 >= 400 → 红（已经分不出「本批产出」和「历史 WIP」）

用法：
    python _rigcheck/ledger.py [--check] [--json] [--list-missing] [根]
    python _rigcheck/run.py ledger [--check]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
YELLOW_DIRTY = 150
RED_DIRTY = 400


def _git(repo: Path, *args: str) -> str:
    try:
        cp = subprocess.run(["git", "-C", str(repo), *args], capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return ""
    return cp.stdout if cp.returncode == 0 else ""


def ledger_root(root: Path | None = None) -> Path:
    return Path(root) if root else ROOT / "_rigcheck" / "reports"


def scan(root: Path | None = None) -> dict:
    """账仓现状：脏件分类、已跟踪缺失件、跟踪总数、HEAD 与它多大了。"""
    repo = ledger_root(root)
    out = {"repo": str(repo), "ok": False, "why": "",
           "dirty": 0, "modified": 0, "deleted": 0, "untracked": 0,
           "missing": [], "tracked": 0, "head": "", "head_age_h": None}
    if not _git(repo, "rev-parse", "--git-dir").strip():
        out["why"] = "不是 git 仓（公开 clone 或未初始化）"
        return out
    st = _git(repo, "status", "--porcelain", "-z")
    for item in st.split("\0"):
        if not item:
            continue
        code, path = item[:2], item[3:]
        out["dirty"] += 1
        if code[0] == "D" or code[1] == "D":
            out["deleted"] += 1
        elif code.startswith("??"):
            out["untracked"] += 1
        else:
            out["modified"] += 1
    out["missing"] = [p for p in _git(repo, "ls-files", "--deleted", "-z").split("\0") if p]
    out["tracked"] = len([p for p in _git(repo, "ls-files", "-z").split("\0") if p])
    out["head"] = _git(repo, "rev-parse", "--short", "HEAD").strip()
    ct = _git(repo, "log", "-1", "--format=%ct").strip()
    if ct.isdigit():
        out["head_age_h"] = round((time.time() - int(ct)) / 3600.0, 1)
    out["ok"] = True
    return out


def verdict(s: dict) -> tuple[str, list]:
    """(判词, 原因列表)。RED / YELLOW / OK。"""
    if not s.get("ok"):
        return "SKIP", [s.get("why") or "账仓不可读"]
    why = []
    if s["missing"]:
        why.append(f"{len(s['missing'])} 件已跟踪但不在盘——账里的引证点不开（docs/219 账/料判据）")
    if s["dirty"] >= RED_DIRTY:
        why.append(f"脏件 {s['dirty']} ≥ {RED_DIRTY}——本批产出与历史 WIP 已分不开")
    if why:
        return "RED", why
    if s["dirty"] >= YELLOW_DIRTY:
        return "YELLOW", [f"脏件 {s['dirty']} ≥ {YELLOW_DIRTY}——产出节奏正常，但到了该收口的点"]
    return "OK", []


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ledger", add_help=True)
    ap.add_argument("root", nargs="?", default=None)
    ap.add_argument("--check", action="store_true", help="只判词：RED 退出 1（pre-commit/doctor 用）")
    ap.add_argument("--json", dest="json_out", default=None)
    ap.add_argument("--list-missing", action="store_true", help="逐件列出已跟踪但不在盘的件")
    a = ap.parse_args(list(argv or []))

    s = scan(a.root)
    v, why = verdict(s)
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(dict(s, verdict=v, reasons=why),
                                               ensure_ascii=False, indent=1), encoding="utf-8")
    if a.check:
        print(f"ledger: {v}" + (f"（{'；'.join(why)}）" if why else ""))
        return 1 if v == "RED" else 0
    print(f"ledger: {v}")
    print(f"  账仓 {s['repo']}  HEAD {s['head'] or '?'}"
          + (f"  最近提交 {s['head_age_h']}h 前" if s["head_age_h"] is not None else ""))
    print(f"  跟踪 {s['tracked']} 件 / 脏 {s['dirty']}（改 {s['modified']} · 删 {s['deleted']} · 未跟踪 {s['untracked']}）")
    print(f"  已跟踪却不在盘 {len(s['missing'])} 件")
    if a.list_missing:
        for p in s["missing"]:
            print("   - " + p)
    for w in why:
        print("  · " + w)
    return 1 if v == "RED" else 0


if __name__ == "__main__":
    import os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from rigcheck_util import ensure_utf8_stdio   # 同目录恒在：别用 try/except 兜成静默吞异常
    ensure_utf8_stdio()
    sys.exit(main(sys.argv[1:]))
