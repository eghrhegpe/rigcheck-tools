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

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()  # 直跑打印 ✓⚠ 时 Windows/重定向编码兜底（toollint/stdio-guard）
ROOT = HERE.parent
CHECKS = HERE / "reports" / "checks"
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
    "tools.verdict": "_rigcheck/",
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
}


def _read_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _int(pattern: str, text: str) -> int | None:
    m = re.search(pattern, text)
    return int(m.group(1)) if m else None


def _git_head(short: bool = False, repo: Path | None = None) -> str:
    args = ["git", "-C", str(repo or ROOT), "rev-parse"] + (["--short", "HEAD"] if short else ["HEAD"])
    try:
        cp = subprocess.run(args, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    return cp.stdout.strip() if cp.returncode == 0 else ""


def _dirty_count(repo: Path) -> int | None:
    """未提交/未跟踪件数（含 --ignored=matching 会把整树重扫，这里不加）。"""
    if not (repo / ".git").exists():
        return None
    try:
        cp = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                            capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if cp.returncode != 0:
        return None
    return len([ln for ln in cp.stdout.splitlines() if ln.strip()])


def _table_expired() -> int | None:
    """table 过期块数：现算一次（缓存键 rev3 已保证不拿旧判词）。"""
    try:
        cp = subprocess.run([sys.executable, str(HERE / "run.py"), "table", "--check"],
                            cwd=str(ROOT), capture_output=True, text=True, timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return _int(r"table-check：(\d+) 个", cp.stdout or "")


def collect(run_table: bool = True) -> dict:
    """把各闸门读数汇成一条快照（纯读；唯一写入是 subprocess 的 stdout 缓冲）。"""
    m: dict[str, object] = {}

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

    s = _read_json(HERE / "reports" / "status.json")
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
    out.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"json → {out}")
    return 0


def _now() -> str:
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%S")


if __name__ == "__main__":
    sys.exit(main())
