# -*- coding: utf-8 -*-
"""gate_snapshot.py — 闸门读数的现状快照与差集（2026-12-09，只读）

**为什么有它**：2026-12-09 17:20–18:00，`table --check` 的读数在 40 分钟里
5 → 0 → 1 → 2，但没人能当场回答「是我改坏了，还是别的线又加了一件」。
每次只能靠人回忆谁在写什么，结论不可复现。

这里只做一件事：把各闸门的 **(rc, 关键计数)** 从既有产物汇总成一条快照，
`--diff` 报出「哪一项变了、落在谁的域」。**不重跑任何慢闸门**：
entry/docs/tools 的口径直接读 `reports/checks/guard.json`（最后一次全量 guard），
资产读数读 `reports/status.json`；只有 table 现算一次（~2s，纯读）。

用法：
    python _rigcheck/run.py snapshot            # 现算 + 与上次比 + 写盘
    python _rigcheck/run.py snapshot --dry-run  # 现算 + 与上次比，不写盘
    python _rigcheck/run.py snapshot --show     # 只读盘上最新快照，不现算

判据边界：快照是**读数**，不进红项。它的用途是归因（谁的域变了），
不是「变了就红」——并行线正常产出也应当让计数变化。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import write_json, run_capture, git_argv, py_argv  # noqa: E402
from paths_hash import LOGICAL_TOOL_PREFIX_SLASH, reports_root, REPO_ROOT  # noqa: E402  报告根唯一事实源

import riglib

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()  # 直跑打印 ✓⚠ 时 Windows/重定向编码兜底（toollint/stdio-guard）
ROOT = REPO_ROOT
CHECKS = reports_root() / "checks"
DEFAULT_OUT = CHECKS / "snapshot.json"
HISTORY_KEEP = 10

# 指标 → 谁的域（归因用）。规则只认这三个来源，不猜。
DOMAIN = {
    "guard.verdict": "全仓（entry+docs+tools 聚合）",
    "guard.blocked": "全仓（entry+docs+tools 聚合）",
    "guard.head_fresh": "全仓（缓存对应当前 HEAD 否）",
    "entry.verdict": ".agents/skills + AGENTS.md",
    "docs.problems": "docs/",
    "docs.notes": "docs/",
    "tools.verdict": LOGICAL_TOOL_PREFIX_SLASH,
    "tools.index_count": "_rigcheck/（docs/016 生成块）",
    "worktree.main_dirty": "工作树（主仓未提交件：文档/索引/资产说明）",
    "worktree.rig_dirty": "工作树（_rigcheck 未提交件：脚本/读数）",
    "worktree.main_head": "主仓 HEAD（提交动作）",
    "worktree.rig_head": "_rigcheck HEAD（提交动作）",
    "status.red": "资产台账（rigcheck-dist / 交付件）",
    "status.yellow": "资产台账（rigcheck-dist / 交付件）",
    "status.assets": "资产台账（rigcheck-dist / 交付件）",
    "status.unjudgeable": "资产台账（rigcheck-dist / 交付件）",
    "status.generated": "资产台账（rigcheck-dist / 交付件）",
    "index.expired": "docs/016 + INDEX（生成块）",
    "worktree.stable": "工作树（采集期间是否被并行提交/改动穿过）",
    "worktree.fence": "工作树（采集前后 HEAD/脏件签名的变化）",
    "freeze.readout_gone": "账仓读数（readout_fp_baseline 已失效条目数，D12）",
    "freeze.reports_gone": "账仓根级（reports_root_baseline 已失效条目数，D12）",
    "freeze.accounts_missing": "账仓（已跟踪却不在盘的件数，ledger）",
    "ledger.tracked": "账仓（跟踪总件数，ledger scan）",
    "ledger.added_7d": "账仓（近 7 天新增件数，ledger --growth，D13）",
    "ledger.growth_alerts": "账仓（增速黄线条数，ledger --growth，D13）",
}


def _read_json(p):
    return riglib.read_json_or(p, {})


def _int(pattern: str, text: str) -> int | None:
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None


def _git_head(short: bool = False, repo: Path | None = None) -> str:
    args = git_argv(str(repo or ROOT), "rev-parse", ["--short", "HEAD"] if short else ["HEAD"])
    try:
        cp = run_capture(args, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return cp.stdout.strip() if cp.returncode == 0 else ""


def _dirty_count(repo: Path) -> int | None:
    """未提交/未跟踪件数（含 --ignored=matching 会把整树重扫，这里不加）。"""
    if not (repo / ".git").exists():
        return None
    try:
        cp = run_capture(git_argv(str(repo), "status", "--porcelain"), timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp.returncode != 0:
        return None
    return len([ln for ln in cp.stdout.splitlines() if ln.strip()])


def _table_expired() -> int | None:
    """table 过期块数：现算一次（缓存键 rev3 已保证不拿旧判词）。"""
    try:
        cp = run_capture(py_argv(HERE / "run.py", "table", "--check"), cwd=str(ROOT), timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return _int(r"table-check：(\d+) 个", cp.stdout or "")


def _freeze_counts():
    """三份冻结名单的「已失效条目数」（D12）：这数只该往下走，上去了说明名单在豁免旧账。

    readout 那项要逐份读 json（约 7s），所以和 table 一样由调用方决定跑不跑。
    """
    ro = rr = am = None
    try:
        import toollint
    except ImportError:            # 公开 clone 里 toollint 可能不在：三项一律 <缺>
        toollint = None
    if toollint is not None:
        try:
            ro = len(toollint.check_readout_fingerprints(HERE)[1])
        except Exception:          # 单点失败不该让整张快照读不出来
            ro = None
        try:
            rr = len(toollint.check_reports_root_growth(ROOT)[1])
        except Exception:
            rr = None
    try:
        from infrastructure.reports import ledger
    except ImportError:
        ledger = None
    if ledger is not None:
        try:
            am = len(ledger.scan().get("missing") or [])
        except Exception:
            am = None
    return ro, rr, am


def _fence() -> tuple:
    """采集的「树静止」栅栏：两仓 HEAD + 脏件数。

    2026-12-09 实测（D10）：`test_roundtrip_and_history` 首跑红「同一棵树两次读数不一致」，
    根因是 collect 跑一次约 1~3s，期间别的会话正在开分支/提交/加件——一次快照可能
    前半段读的是 A 树、后半段读的是 B 树，diff 出来的「变化」是拼接噪声，不是因果。
    判据必须自证「读数期间树没动」，否则 snapshot 只是又一个会飘的读数。
    """
    return (_git_head(short=True), _dirty_count(ROOT),
            _git_head(short=True, repo=HERE), _dirty_count(HERE))


def _fence_verdict(f0: tuple, f1: tuple) -> tuple[bool, str]:
    """纯函数（可测）：两栅栏相同 ⇒ 采集期静止。差异压成一行，便于写进快照。"""
    if f0 == f1:
        return True, ""
    fields = ("main_head", "main_dirty", "rig_head", "rig_dirty")
    diffs = [f"{k}: {a} → {b}" for k, a, b in zip(fields, f0, f1) if a != b]
    return False, "；".join(diffs)


def collect(run_table: bool = True, _fence_fn=None, run_freeze: bool = True) -> dict:
    """把各闸门读数汇成一条快照（纯读；唯一写入是 subprocess 的 stdout 缓冲）。

    `_fence_fn` 只为测试注入（默认取真仓 HEAD/脏件数）；采集结束再取一次，
    两次不同就把 `worktree.stable=False` 写进指标，由 main 拒绝落盘。
    """
    m: dict[str, object] = {}
    fence0 = (_fence_fn or _fence)()

    g = _read_json(CHECKS / "guard.json")
    if g:
        m["guard.verdict"] = g.get("verdict")
        m["guard.blocked"] = g.get("blocked")
        m["guard.head_fresh"] = bool(g.get("head")) and g.get("head") == _git_head(short=True)
        for row in g.get("rows", []):
            if row.get("key") == "entry":
                sm = row.get("summary") or ""
                m["entry.verdict"] = sm.rsplit("判词:", 1)[-1].strip() if "判词:" in sm else sm
            elif row.get("key") == "docs":
                sm = row.get("summary") or ""
                m["docs.problems"] = _int(r"(\d+) 个问题", sm)
                m["docs.notes"] = _int(r"(\d+) 条提醒", sm)
            elif row.get("key") == "tools":
                m["tools.verdict"] = row.get("summary")

    d16 = next(iter(sorted((ROOT / "docs").glob("016-*.md"))), None)
    if d16:
        txt = d16.read_text(encoding="utf-8", errors="replace")
        m["tools.index_count"] = _int(r"(\d+) 个脚本", txt)

    s = _read_json(reports_root() / "status.json")
    if s:
        m["status.red"] = s.get("red")
        m["status.yellow"] = s.get("yellow")
        m["status.assets"] = len(s.get("assets") or [])
        m["status.unjudgeable"] = len(s.get("unjudgeable") or [])
        m["status.generated"] = s.get("generated")

    if run_table:
        m["index.expired"] = _table_expired()

    # 工作树本身也是「读数为什么会变」的证据：别的线加件/提交通常先在这里露头
    rig = HERE
    m["worktree.main_head"] = _git_head(short=True) or None
    m["worktree.rig_head"] = _git_head(short=True, repo=rig)
    m["worktree.main_dirty"] = _dirty_count(ROOT)
    m["worktree.rig_dirty"] = _dirty_count(rig)

    if run_freeze:                # D12：名单失效条目数进快照，diff 里才看得见「名单在变松」
        ro, rr, am = _freeze_counts()
        if ro is not None:
            m["freeze.readout_gone"] = ro
        if rr is not None:
            m["freeze.reports_gone"] = rr
        if am is not None:
            m["freeze.accounts_missing"] = am

    try:                    # D13：账仓增速进快照，diff 里才看得见「谁在倒料」
        from infrastructure.reports import ledger as _ledger
        g7 = _ledger.growth(days=7)
        m["ledger.tracked"] = _ledger.scan().get("tracked")
        m["ledger.added_7d"] = g7.get("added")
        m["ledger.growth_alerts"] = len(g7.get("alerts") or [])
    except (ImportError, OSError, ValueError, KeyError, TypeError):
        pass

    fence1 = (_fence_fn or _fence)()
    stable, why = _fence_verdict(fence0, fence1)
    m["worktree.stable"] = stable
    if not stable:
        m["worktree.fence"] = why
    return {k: v for k, v in m.items() if v is not None}


def diff(prev: dict | None, cur: dict) -> list[str]:
    """逐指标比；只在值变了时出一行，带出处与域。"""
    if not prev:
        return []
    out = []
    for k in sorted(set(prev) | set(cur)):
        a, b = prev.get(k, "<缺>"), cur.get(k, "<缺>")
        if a == b:
            continue
        out.append(f"{k}: {a} → {b}   [{DOMAIN.get(k, '未登记域')}]")
    return out


def _load(p: Path) -> dict:
    return _read_json(p)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="run.py snapshot", description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="现算并比，不写盘")
    ap.add_argument("--show", action="store_true", help="只读盘上最新快照，不现算")
    ap.add_argument("--json", default=str(DEFAULT_OUT), help="快照落点（默认 reports/checks/snapshot.json）")
    a = ap.parse_args(argv)
    out = Path(a.json)

    doc = _load(out)
    latest = doc.get("latest") or {}

    if a.show:
        if not latest:
            print("× 没有快照：先跑 python _rigcheck/run.py snapshot")
            return 1
        print(f"快照 {latest.get('ts')}（{len(latest.get('metrics', {}))} 项）")
        for k, v in sorted(latest.get("metrics", {}).items()):
            print(f"  {k:22s} {v}   [{DOMAIN.get(k, '未登记域')}]")
        return 0

    cur = collect()
    if cur.get("worktree.stable") is False:
        print(f"× 采集期间树变了（{cur.get('worktree.fence')}）：这份快照跨了两棵树，不写盘。")
        print("  等并行提交停下再跑一次；读数不跨树是快照的前提，不是可选项。")
        return 2
    changes = diff(latest.get("metrics") or {}, cur)

    print(f"快照 {len(cur)} 项" + (f"；盘上一条 {latest.get('ts')}" if latest else "（首次）"))
    if changes:
        print(f"变化 {len(changes)} 项：")
        for c in changes:
            print(f"  · {c}")
    else:
        print("与上一条一致" if latest else "无基线可比")

    if a.dry_run:
        print("（--dry-run：未写盘）")
        return 0

    hist = doc.get("history") or []
    hist.append({"ts": latest.get("ts"), "metrics": latest.get("metrics")})
    hist = hist[-HISTORY_KEEP:]
    new = {"schema": 1, "latest": {"ts": _now(), "metrics": cur}, "history": hist}
    out.parent.mkdir(parents=True, exist_ok=True)
    write_json(out, new, indent=1)
    print(f"json → {out}")
    return 0


def _now() -> str:
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%S")


if __name__ == "__main__":
    sys.exit(main())
