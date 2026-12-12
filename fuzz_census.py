# -*- coding: utf-8 -*-
"""fuzz_census.py — 动态攻击：给每个非 bpy 的 CLI 脚本喂畸形参数，数 traceback（2026-12-12）。

为什么静态判据抓不到：一个脚本会不会在坏参数下抛栈，取决于 `argparse` 之后那几十行
怎么写——`Path(a.src)` 直接开文件、`obj_peek(a.obj)` 内部再开，静态看都"正常"。
只有真跑一次才知道。这类错用户第一眼就看见（一整屏 traceback），而正确行为是用法 + rc=2。

用法：
    python _rigcheck/fuzz_census.py                 # 全量普查（167 个脚本，约 40s）
    python _rigcheck/fuzz_census.py --check         # 与基线比，新增 traceback → rc=1（可进钩子）
    python _rigcheck/fuzz_census.py --json out.json

判据：rc ∈ {0,1,2} 且 stderr 无 "Traceback (most recent call last)"；超时算「卡住」，也是缺陷。
基线见 fuzz_baseline.FROZEN（22 个脚本，首测 22/167）。
"""
from __future__ import annotations

import argparse
import pathlib
import concurrent.futures as cf
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
BAD_ARG = "@@@"


def candidates():
    out = []
    for f in sorted(HERE.glob("*.py")):
        try:
            head = f.read_text(encoding="utf-8", errors="replace")[:3000]
        except OSError:
            continue
        if "import bpy" in head or "argparse" not in head:
            continue
        out.append(f)
    return out


def probe(f: Path):
    try:
        r = subprocess.run([sys.executable, str(f), BAD_ARG], cwd=str(ROOT),
                           capture_output=True, text=True, timeout=25)
    except subprocess.TimeoutExpired:
        return {"file": f.name, "kind": "timeout", "detail": ">25s 未退出"}
    err = r.stderr or ""
    if "Traceback (most recent call last)" in err:
        last = [l for l in err.strip().splitlines() if l.strip()][-1]
        return {"file": f.name, "kind": "traceback", "detail": last[:160], "rc": r.returncode}
    if r.returncode not in (0, 1, 2):
        return {"file": f.name, "kind": "bad-rc", "detail": f"rc={r.returncode}"}
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="与基线比较，新增即 rc=1")
    ap.add_argument("--json", metavar="PATH")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--prune", action="store_true", help="用本次结果重写基线（只该在清零后跑）")
    a = ap.parse_args(argv)

    cands = candidates()
    found = []
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        for r in ex.map(probe, cands):
            if r:
                found.append(r)

    by_file = {x["file"]: x for x in found}
    print(f"fuzz：扫 {len(cands)} 个脚本，带 traceback/超时/坏退出码 {len(found)} 个")
    for name in sorted(by_file):
        print(f"  {name:34s} {by_file[name]['detail']}")

    if a.json:
        Path(a.json).write_text(json.dumps({"scanned": len(cands), "found": found}, ensure_ascii=False, indent=1))

    if a.prune:
        import fuzz_baseline
        cur = sorted({Path(n).stem for n in by_file})
        body = "FROZEN = {\n" + "".join(f"    {n!r},\n" for n in cur) + "}" if cur else "FROZEN = {}   # 2026-12-12 清零留哨兵：不是漏写，是 0 个"
        src = pathlib.Path(fuzz_baseline.__file__).read_text(encoding="utf-8")
        head = src.split("FROZEN =")[0]
        pathlib.Path(fuzz_baseline.__file__).write_text(head + body + "\n", encoding="utf-8")
        print(f"fuzz/prune：基线写成 {len(cur)} 个")
        return 0

    if a.check:
        import fuzz_baseline
        frozen = set(fuzz_baseline.FROZEN)
        cur = {Path(n).stem for n in by_file}
        new = sorted(cur - frozen)
        gone = sorted(frozen - cur)
        if gone:
            print(f"· 基线可收紧 {len(gone)} 个：" + " ".join(gone[:10]))
        if new:
            print("× 新增畸形参数下崩的脚本：" + " ".join(new))
            return 1
        print(f"fuzz/check：新增 0 / 存量 {len(frozen)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
