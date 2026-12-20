# -*- coding: utf-8 -*-
"""gate_snap.py — 闸门对拍：把体检命令的输出拍成快照，改完逐字比。

改闸门（提速、重构、加缓存）最怕「快是快了，判据悄悄变了」。这个工具只干两件事：

    python _rigcheck/gate_snap.py snap          # 拍快照 → reports/gates/<gate>.txt
    python _rigcheck/gate_snap.py diff          # 重跑并逐字比，有差就打印 diff、rc=1
    python _rigcheck/gate_snap.py diff --gate toollint   # 只比一项

快照里只留判据文本：耗时（`⏱ 12.3s`）、仓根绝对路径、/tmp 夹具路径都归一化掉，
否则每次跑都在变，比对全是噪声。**行序保留**——顺序变了说明判据组织变了，也该看见。
"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import run_capture, py_argv  # noqa: E402
from paths_hash import reports_root, REPO_ROOT  # noqa: E402  报告根唯一事实源


import argparse
import difflib
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
ROOT = REPO_ROOT
SNAP_DIR = reports_root() / "gates"

# 要拍的闸门：名字 → run.py 子命令（None = 直接用备选命令）
GATES = {
    "entrycheck": ["entrycheck"],
    "toollint": ["toollint"],
    "status": ["status"],
    "table": ["table"],
    "docslint": ["docslint"],
    "layout": ["layout", "."],
}

_RE_TIME = re.compile(r"\d+\.\d+\s*s\b")
_RE_TIMING_LINE = re.compile(r"^\s*(?:⏱|·\s*耗时)")
_RE_CACHE_LINE = re.compile(r"^\[cache\]")
_RE_TMP = re.compile(r"/tmp/[^\s\n:：]+")


def normalize(text: str, root: Path = ROOT) -> str:
    """抹掉每次都变的部分：耗时、绝对路径、临时目录。判据文本一字不动。"""
    out = []
    for ln in text.splitlines():
        if _RE_TIMING_LINE.match(ln) or _RE_CACHE_LINE.match(ln):
            continue
        ln = ln.replace(str(root), "<ROOT>")
        ln = ln.replace(str(root.resolve()), "<ROOT>")
        ln = _RE_TMP.sub("<TMP>", ln)
        ln = _RE_TIME.sub("<T>", ln)
        out.append(ln.rstrip())
    while out and not out[-1]:
        out.pop()
    return "\n".join(out) + ("\n" if out else "")


def run_gate(name: str) -> tuple[int, str]:
    argv = py_argv(HERE / "run.py", *GATES[name]) + ["--no-cache"]
    r = run_capture(argv, cwd=str(ROOT), encoding="utf-8", errors="replace")
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def snap(gates: list[str]) -> int:
    SNAP_DIR.mkdir(parents=True, exist_ok=True)
    for name in gates:
        sub, text = run_gate(name)
        path = SNAP_DIR / f"{name}.txt"
        path.write_text(f"rc={sub}\n" + normalize(text), encoding="utf-8")
        print(f"[snap] {name}: rc={sub} → {path.relative_to(ROOT)}")
    return 0


def diff(gates: list[str], verbose: bool) -> int:
    bad = 0
    for name in gates:
        base_path = SNAP_DIR / f"{name}.txt"
        if not base_path.exists():
            print(f"[diff] {name}: 没有基线快照（先跑 snap）")
            bad += 1
            continue
        before = base_path.read_text(encoding="utf-8")
        rc, text = run_gate(name)
        now = f"rc={rc}\n" + normalize(text)
        if before == now:
            print(f"[diff] {name}: 一致")
            continue
        bad += 1
        print(f"[diff] {name}: 不一致")
        for ln in difflib.unified_diff(before.splitlines(), now.splitlines(),
                                       fromfile=f"{name}@baseline", tofile=f"{name}@now",
                                       lineterm="", n=2 if not verbose else 999):
            print(ln)
    if bad:
        print(f"\n对拍：{bad} 项不一致")
        return 1
    print("\n对拍：全部一致")
    return 0


def _audit() -> int:
    """对拍之前先查缓存键：指纹漏了判据代码，对拍比出来的也可能是旧判词。"""
    from infrastructure.ci import gate_cache
    errs = gate_cache.audit()
    for e in errs:
        print(f"× 缓存键自查：{e}")
    if errs:
        print("× 指纹不完整，先修 gate_cache.GATE_SCOPE 再对拍")
        return 1
    return 0


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    if _audit():
        return 2
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("snap", "diff"))
    ap.add_argument("--gate", action="append", default=[], help="只处理指定项（可重复）")
    ap.add_argument("--verbose", action="store_true", help="diff 给全上下文")
    a = ap.parse_args(argv)
    gates = a.gate or sorted(GATES)
    unknown = [g for g in gates if g not in GATES]
    if unknown:
        print(f"× 未知闸门：{unknown}（可选：{sorted(GATES)}）")
        return 2
    return snap(gates) if a.action == "snap" else diff(gates, a.verbose)


if __name__ == "__main__":
    sys.exit(main())
