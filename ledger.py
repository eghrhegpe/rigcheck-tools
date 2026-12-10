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
from collections import Counter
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


ROOT_LEVEL = "（根级）"
# 增速黄线（按 7 天口径，窗口放大/缩小按天数等比缩放）：单目录 / 根级
GROWTH_DIR_YELLOW_PER_7D = 300
GROWTH_ROOT_YELLOW_PER_7D = 30


def _bucket(path: str, levels: int = 2) -> str:
    """新增件归到「二级目录」：`fixtures/shots/x.json`→`fixtures/shots`；根级散件单列。

    先剥掉文件名再取前 `levels` 段——`fx/0.json` 归 `fx`，不是 `fx/0.json`。
    """
    dirs = [p for p in path.split("/") if p][:-1]
    if not dirs:
        return ROOT_LEVEL
    return "/".join(dirs[:levels])


def growth(root: Path | None = None, days: int = 7) -> dict:
    """账仓增速：近 `days` 天**新增**（A）的件数，按二级目录聚类。

    为什么（D13）：D11 的 ledger 只看「脏件总数」，看不到「谁在什么时候往里倒料」。
    2026-12-09 实测一次入账 1101 件里 992 是新增，`fixtures/shots/` 占 402（89 个参数
    扫描组、每组固定 3–7 件证据 json）。脏件数只在 150/400 两条线上报警，增速完全没有判据。
    """
    repo = ledger_root(root)
    out = {"days": days, "added": 0, "per_day": 0.0, "dirs": [],
           "root_level": 0, "ok": False, "why": ""}
    if not _git(repo, "rev-parse", "--git-dir").strip():
        out["why"] = "不是 git 仓（公开 clone 或未初始化）"
        return out
    txt = _git(repo, "-c", "core.quotepath=false", "log", f"--since={days}.days.ago", "--diff-filter=A",
               "--name-only", "--format=")
    seen, paths = set(), []
    for line in txt.split("\n"):
        p = line.strip()
        if p and p not in seen:          # 同一路径跨多次提交只算一件
            seen.add(p)
            paths.append(p)
    out["ok"] = True
    out["added"] = len(paths)
    out["per_day"] = round(len(paths) / max(days, 1), 1)
    counts = Counter(_bucket(p) for p in paths)
    out["dirs"] = counts.most_common()
    out["root_level"] = counts.get(ROOT_LEVEL, 0)
    out["alerts"] = growth_alerts(out)
    return out


def growth_alerts(g: dict) -> list:
    """增速黄线（纯函数，可测）：单二级目录 > 300/7 天，或根级 > 30/7 天。

    为什么黄而不是红：产出节奏本身是正常的（一天 165 件）；黄线提醒「这个落点正在堆积」，
    该由写侧改落点或定期归档，而不是让闸门阻断提交。
    """
    days = max(int(g.get("days") or 7), 1)
    dir_thr = GROWTH_DIR_YELLOW_PER_7D * days / 7
    root_thr = GROWTH_ROOT_YELLOW_PER_7D * days / 7
    out = []
    for key, n in g.get("dirs") or []:
        thr = root_thr if key == ROOT_LEVEL else dir_thr
        if n > thr:
            out.append({"dir": key, "added": int(n), "threshold": round(thr, 1)})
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
    ap.add_argument("--growth", action="store_true", help="近 N 天新增件按二级目录聚类（D13）")
    ap.add_argument("--days", type=int, default=7, help="growth 窗口天数（默认 7）")
    ap.add_argument("--top", type=int, default=12, help="growth 只列前 N 个目录")
    a = ap.parse_args(list(argv or []))

    if a.growth:
        g = growth(a.root, a.days)
        if a.json_out:
            Path(a.json_out).write_text(json.dumps(g, ensure_ascii=False, indent=1), encoding="utf-8")
        if not g["ok"]:
            print(f"ledger/growth: SKIP（{g['why']}）")
            return 0
        print(f"ledger/growth：近 {a.days} 天新增 {g['added']} 件（{g['per_day']}/天）")
        for key, n in g["dirs"][:a.top]:
            print(f"  {n:6d}  {key}")
        if g["root_level"]:
            print(f"  · 根级散件 {g['root_level']} 件（与 reports-root-frozen 同源）")
        for al in g.get("alerts") or []:
            print(f"  · 黄线：{al['dir']} 新增 {al['added']} 件 > 阈值 {al['threshold']}/窗口"
                  f"——落点在堆积，由写侧改落点或定期归档")
        return 0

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
