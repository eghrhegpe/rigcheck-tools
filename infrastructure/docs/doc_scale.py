# -*- coding: utf-8 -*-
"""doc_scale.py — 文档规模预算：总行数 / 现役行数只减不增的体量棘轮。

为什么存在：docs 从 2026-12-02 的 185 篇 / 22,590 行涨到 2026-12-16 的
455 篇 / 66,900+ 行（另 skill references 59 篇 / 9,033 行）——「新文档先问它改变动作吗」
只是倡议，没有闸门，规模就会持续长。本工具把「控制文档规模」落成可复算的预算：

  范围：docs/*.md（不含 docs/_archive/）+ .agents/skills/**/*.md + AGENTS.md / ACTIVE.md / README.md
  口径：物理行数（splitlines）；docs 按头部 `服役：` 分 现役 / 证据 / 归档（无头单列）；
        skills 单列（没有服役头）；入口三件按各自服役字段归类。
  预算（2026-12-19 调）：现役行数越线硬拦（阅读成本核心）；总行数越线只提示不拦
       （技能卡/证据补实测是正常增长，不该每次重冻基线）；基线只收 git 跟踪文件，
       未提交 WIP 不进预算；缩减时可跑 --write-baseline 下调。
       单篇 >1200 行只提示不拦（拆不拆是内容判断，不是机器能替的）。

用法：
  python _rigcheck/infrastructure/docs/doc_scale.py                 # 报告：现算 vs 基线 + 最大篇 + 增长源
  python _rigcheck/infrastructure/docs/doc_scale.py --check         # 现役行数超预算 rc=1；总行数增长只警告
  python _rigcheck/infrastructure/docs/doc_scale.py --write-baseline  # 重新冻结（只统计 git 跟踪文件；清理/归档后应下调）
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import re
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
from core.docs_scope import corpus_files  # noqa: E402
from proc_io import git_bytes, read_json_dict, write_json  # noqa: E402

BASELINE_PATH = HERE / "doc_scale_baseline.json"
LONG_DOC = 1200          # 单篇超长提示线（仅提示，不拦）
TOP_N = 12

_SERVICE_RE = re.compile(r"^>\s*服役[：:]\s*(现役|证据|归档)", re.M)
_CLASSES = ("现役", "证据", "归档", "无头", "skill")


def corpus(root: Path) -> list[Path]:
    return corpus_files(root)


def _cls_of(rel: str, text: str) -> str:
    if rel.startswith(".agents/skills/"):
        return "skill"
    m = _SERVICE_RE.search(text[:1000])
    return m.group(1) if m else "无头"


def _tracked_files(root: Path) -> set[str] | None:
    """git 仓库里返回跟踪文件相对路径集合；非 git 目录返回 None（测试/临时目录用全量）。"""
    raw = git_bytes(root, "ls-files", "-z")
    if raw is None:
        return None
    return {x for x in raw.decode("utf-8", "ignore").split("\0") if x}


def scan(root: Path) -> dict:
    """返回 {相对路径: {"lines": n, "cls": ...}}（按路径排序）；git 仓库只统计跟踪文件。"""
    root = Path(root)
    tracked = _tracked_files(root)
    out = {}
    for p in corpus(root):
        rel = p.resolve().relative_to(root.resolve()).as_posix()
        if tracked is not None and rel not in tracked:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        out[rel] = {"lines": len(text.splitlines()), "cls": _cls_of(rel, text)}
    return dict(sorted(out.items()))


def totals(files: dict) -> dict:
    """总账：总行数 / 篇数 / 现役行数 / 各类行数。"""
    by_cls = {c: [0, 0] for c in _CLASSES}
    total = 0
    for meta in files.values():
        c = meta["cls"] if meta["cls"] in by_cls else "无头"
        by_cls[c][0] += 1
        by_cls[c][1] += meta["lines"]
        total += meta["lines"]
    active = by_cls["现役"][1]
    return {"total_lines": total, "files": len(files), "active_lines": active,
            "by_cls": {c: {"files": v[0], "lines": v[1]} for c, v in by_cls.items()}}


def _load_baseline() -> dict:
    return read_json_dict(BASELINE_PATH)


def write_baseline(root: Path) -> int:
    files = scan(root)
    tot = totals(files)
    data = {
        "frozen_at": __import__("datetime").date.today().isoformat(),
        "budget": {"total_lines": tot["total_lines"], "active_lines": tot["active_lines"]},
        "files": files,
    }
    write_json(BASELINE_PATH, data, indent=1, sort_keys=True, newline=True)
    print(f"doc-scale：基线已冻结 → {BASELINE_PATH.name}"
          f"（{tot['files']} 篇 / {tot['total_lines']} 行；现役 {tot['active_lines']} 行）")
    return 0


def _report_diff(cur: dict, base_files: dict) -> tuple[list, list]:
    new = [(rel, m["lines"]) for rel, m in cur.items() if rel not in base_files]
    grown = []
    shrunk = []
    for rel, m in cur.items():
        if rel in base_files:
            d = m["lines"] - int(base_files[rel].get("lines", 0))
            if d > 0:
                grown.append((rel, d, m["lines"]))
            elif d < 0:
                shrunk.append((rel, d, m["lines"]))
    new.sort(key=lambda t: -t[1])
    grown.sort(key=lambda t: -t[1])
    shrunk.sort(key=lambda t: t[1])
    return new, grown, shrunk


def report(root: Path, check: bool = False) -> int:
    cur = scan(root)
    tot = totals(cur)
    base = _load_baseline()
    budget = base.get("budget") or {}
    base_files = base.get("files") or {}

    print(f"文档规模：{tot['files']} 篇 / {tot['total_lines']} 行"
          f"（现役 {tot['by_cls']['现役']['files']} 篇 / {tot['active_lines']} 行）")
    for c in _CLASSES:
        v = tot["by_cls"][c]
        print(f"  {c:<4} {v['files']:>4} 篇 / {v['lines']:>6} 行")

    if budget:
        dt = tot["total_lines"] - int(budget.get("total_lines", 0))
        da = tot["active_lines"] - int(budget.get("active_lines", 0))
        print(f"预算：总行数 ≤{budget.get('total_lines')}（现 {dt:+d}）"
              f" / 现役 ≤{budget.get('active_lines')}（现 {da:+d}）")
    else:
        dt = da = 0
        print("预算：无基线（首次使用请跑 --write-baseline）")

    new, grown, shrunk = _report_diff(cur, base_files) if base_files else ([], [], [])
    if new:
        print(f"新增 {len(new)} 篇 / +{sum(n for _, n in new)} 行：")
        for rel, n in new[:TOP_N]:
            print(f"  +{n:>5}  {rel}")
    if grown:
        print(f"增长 {len(grown)} 篇 / +{sum(d for _, d, _ in grown)} 行：")
        for rel, d, now_n in grown[:TOP_N]:
            print(f"  {d:+6d}  {rel}  (现 {now_n})")
    if shrunk:
        print(f"缩减 {len(shrunk)} 篇 / {sum(d for _, d, _ in shrunk)} 行：")
        for rel, d, now_n in shrunk[:TOP_N]:
            print(f"  {d:+6d}  {rel}  (现 {now_n})")

    long_docs = sorted(((rel, m["lines"], m["cls"]) for rel, m in cur.items()
                        if m["lines"] > LONG_DOC), key=lambda t: -t[1])
    if long_docs:
        print(f"超长篇（>{LONG_DOC} 行，仅提示）：{len(long_docs)} 篇 / "
              f"{sum(n for _, n, _ in long_docs)} 行")
        for rel, n, cls in long_docs[:TOP_N]:
            print(f"  {n:>5}  [{cls}] {rel}")

    problems = []
    warnings = []
    if check and budget:
        if tot["total_lines"] > int(budget.get("total_lines", 0)):
            warnings.append(f"文档总行数 {tot['total_lines']} > 基线 {budget.get('total_lines')}"
                            f"（+{dt}）——仅提示；技能卡/证据增补不拦，缩减后可跑 --write-baseline 下调")
        if tot["active_lines"] > int(budget.get("active_lines", 0)):
            problems.append(f"现役文档行数 {tot['active_lines']} > 预算 {budget.get('active_lines')}"
                            f"（+{da}）——把只作证据的篇改成「服役：证据」或删减")
    for w in warnings:
        print("⚠ " + w)
    for p in problems:
        print("× " + p)
    if check:
        print(f"\ndoc-scale：{'FAIL' if problems else 'OK'}")
        return 1 if problems else 0
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="文档规模预算（只减不增棘轮）")
    ap.add_argument("root", nargs="?", default=".")
    ap.add_argument("--check", action="store_true", help="超预算 rc=1")
    ap.add_argument("--write-baseline", action="store_true", help="按当前全量重新冻结基线")
    a = ap.parse_args(argv)
    root = Path(a.root).resolve()
    if a.write_baseline:
        return write_baseline(root)
    return report(root, check=a.check)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    raise SystemExit(main())
