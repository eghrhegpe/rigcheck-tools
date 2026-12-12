"""test_cli_fuzz.py — 拿畸形参数攻击 CLI：只许 rc∈{0,1,2}，不许 traceback（2026-12-12）。

为什么：`run.py` 100+ 子命令、几百个脚本，参数解析各写各的。只要有一个脚本在坏参数下
抛 IndexError/TypeError，用户看到的就是一整屏 traceback —— 而正确行为是用法提示 + rc=2。
本测试自动挑出不 import bpy 的脚本，喂三种畸形参数，统计带 traceback 的。
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent

import os

# 默认 8 个固定样本（跑得快）；FUZZ_ALL=1 时抽 25 个 argparse 脚本做广扫。
WIDE = os.environ.get("FUZZ_ALL") == "1"

CANDIDATES = [
    "asset_index.py", "claim_ledger.py", "deform_ledger.py", "entry_check.py",
    "script_inventory.py", "archive.py", "docs_lint.py", "toollint.py",
]

HOSTILE_ARGS = [
    ["--bogus-flag"],
    ["--json"],
    ["@@@"],
]


def _no_bpy(p: Path) -> bool:
    try:
        head = p.read_text(encoding="utf-8", errors="replace")[:4000]
    except OSError:
        return False
    return "import bpy" not in head


class CliFuzz(unittest.TestCase):
    def test_hostile_args_never_traceback(self):
        offenders = []
        ran = 0
        cands = list(CANDIDATES)
        if WIDE:
            pooled = [f.name for f in sorted(HERE.glob("*.py"))
                      if "argparse" in f.read_text(encoding="utf-8", errors="replace")[:3000] and _no_bpy(f)]
            step = max(1, len(pooled) // 17)
            cands = pooled[::step][:25]
        for name in cands:
            p = HERE / name
            if not p.exists() or not _no_bpy(p):
                continue
            for args in HOSTILE_ARGS:
                ran += 1
                try:
                    r = subprocess.run(
                        [sys.executable, str(p), *args],
                        cwd=str(ROOT), capture_output=True, text=True, timeout=30,
                    )
                except subprocess.TimeoutExpired:
                    offenders.append(f"{name} {args} → 超时 30s（卡住）")
                    continue
                err = r.stderr or ""
                if "Traceback (most recent call last)" in err:
                    last = [l for l in err.strip().splitlines() if l.strip()][-1]
                    offenders.append(f"{name} {args} → rc={r.returncode} {last[:90]}")
                elif r.returncode not in (0, 1, 2):
                    offenders.append(f"{name} {args} → 非法退出码 {r.returncode}")
        self.assertGreater(ran, 10, "跑的样本太少")
        self.assertEqual(offenders, [], "畸形参数下抛了 traceback：\n" + "\n".join(offenders))


if __name__ == "__main__":
    unittest.main()
