# -*- coding: utf-8 -*-
"""tools/viewer/sheet_usage.py — 拼图版式的用量台账：谁在调、调多少、还活着没有

    python _rigcheck/sheet_usage.py                 # 汇总（默认读 reports/sheet/usage.jsonl）
    python _rigcheck/sheet_usage.py --json out.json # 机读版
    python _rigcheck/sheet_usage.py --path X.jsonl   # 临时/测试账

数据来自 `tools/viewer/sheet.py --caller` 的 append-only 行（每次成功出图一行）。为什么不在
「盘点时 find -newermt 数文件」：文件数会被 fixture、归档、重渲重复计数，分不清
「验收入口」和「排障入口」；台账按 caller 一行一次，才回答得了「这套界面谁在用」。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import read_jsonl, write_json  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]


def usage_path(reports: Path) -> Path:
    """Keep older checkouts on their existing log until the data repo migrates."""
    current = reports / "sheet" / "usage.jsonl"
    legacy = reports / "sheet_usage.jsonl"
    return legacy if legacy.exists() and not current.exists() else current


DEFAULT = usage_path(reports_root())


def load(path: Path = DEFAULT) -> list[dict]:
    rows = []
    try:
        for r in read_jsonl(path, skip_bad=True):
            if isinstance(r, dict):
                rows.append(r)          # 半截行（并发写）不炸汇总
    except OSError:
        pass
    return rows


def summarize(rows: list[dict]) -> dict:
    by_caller, by_mode = {}, {}
    for r in rows:
        c = r.get("caller") or "unknown"
        m = r.get("mode") or "?"
        e = by_caller.setdefault(c, {"calls": 0, "last": "", "modes": {}})
        e["calls"] += 1
        e["modes"][m] = e["modes"].get(m, 0) + 1
        e["last"] = max(e["last"], r.get("ts") or "")
        by_mode[m] = by_mode.get(m, 0) + 1
    return {
        "schema": 1,
        "total": len(rows),
        "first": min((r.get("ts") or "" for r in rows), default=""),
        "last": max((r.get("ts") or "" for r in rows), default=""),
        "by_caller": dict(sorted(by_caller.items(), key=lambda kv: -kv[1]["calls"])),
        "by_mode": dict(sorted(by_mode.items(), key=lambda kv: -kv[1])),
    }


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()          # ✓/→ 在 GBK 管道下会抛 UnicodeEncodeError（docs/143 #6）
    ap = argparse.ArgumentParser(description="拼图版式用量台账")
    ap.add_argument("--path", default=str(DEFAULT))
    ap.add_argument("--json", default="", help="写机读 JSON")
    a = ap.parse_args(argv)
    rows = load(Path(a.path))
    s = summarize(rows)
    print(f"台账 {a.path}｜{s['total']} 次｜{s['first'] or '-'} → {s['last'] or '-'}")
    if not s["total"]:
        print("（空账：新版式首次出图后才会有一行）")
        return 0
    print(f"{'caller':<18}{'次数':>6}  {'最近':<20}模式")
    for c, e in s["by_caller"].items():
        modes = ",".join(f"{k}×{v}" for k, v in sorted(e["modes"].items(), key=lambda kv: -kv[1]))
        print(f"{c:<18}{e['calls']:>6}  {e['last']:<20}{modes}")
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(a.json), s, indent=1)
        print(f"json → {a.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
