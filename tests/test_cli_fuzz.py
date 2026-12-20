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
    "tools/asset/asset_index.py", "infrastructure/docs/claim_ledger.py", "pose/pose_deform_ledger.py", "infrastructure/docs/entry_check.py",
    "infrastructure/inventory/script_inventory.py", "infrastructure/registry/archive.py", "infrastructure/docs/docs_lint.py", "toollint.py",
    "tools/uv/uv_semantic_check.py", "tools/gate/action_gate.py",
]

HOSTILE_ARGS = [
    ["--bogus-flag"],
    ["--json"],
    ["@@@"],
]


def _run(p: Path, args: list, timeout: int):
    """跑一次候选；超时返回 "TIMEOUT:<秒>"，正常返回 CompletedProcess。"""
    try:
        return subprocess.run(
            [sys.executable, str(p), *args],
            cwd=str(ROOT), capture_output=True, text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return f"TIMEOUT:{timeout}"


def _no_bpy(p: Path) -> bool:
    try:
        body = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return "import bpy" not in body


class CliFuzz(unittest.TestCase):
    def test_hostile_args_never_traceback(self):
        offenders = []
        ran = 0
        cands = list(CANDIDATES)
        if WIDE:
            from diagnostics.probes.fuzz_census import candidates
            pooled = [str(f.relative_to(HERE)) for f in candidates()]
            step = max(1, len(pooled) // 17)
            cands = pooled[::step][:25]
        for name in cands:
            p = HERE / name
            if not p.exists() or not _no_bpy(p):
                continue
            for args in HOSTILE_ARGS:
                ran += 1
                r = _run(p, args, 30)
                if isinstance(r, str) and r.startswith("TIMEOUT"):
                    # 并发负载下 30s 会把"跑得慢"误判成"卡住"（2026-12-13 实测：并发会话跑
                    # 全量测试时本用例红、单跑 95s 全绿）。超时先判嫌疑，单跑复核 60s：
                    # 真卡住（死循环/等输入）两次都会超；只是被挤慢的，复核能过。
                    r = _run(p, args, 60)
                if isinstance(r, str) and r.startswith("TIMEOUT"):
                    offenders.append(f"{name} {args} → 超时（30s + 复核 60s，卡住）")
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
