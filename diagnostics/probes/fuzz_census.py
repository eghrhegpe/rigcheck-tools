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
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import write_json, run_capture, py_argv  # noqa: E402
from paths_hash import REPO_ROOT  # noqa: E402  主仓根唯一来源

import argparse
import pathlib
import concurrent.futures as cf
import json
import subprocess
import tempfile
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
ROOT = REPO_ROOT
BAD_ARG = "@@@"


def _axes(tmpdir: Path):
    """三轴坏参数（2026-12-12 第二轴实测出来的：只测路径不存在会漏掉 2/3 的崩法）。

    missing：路径不存在（复制漏引号）
    dir    ：把目录当文件传（拖错图标）
    empty  ：空文件（导出失败留下 0 字节）
    """
    d = tmpdir / "adir"
    d.mkdir(exist_ok=True)
    e = tmpdir / "empty.txt"
    e.write_text("", encoding="utf-8")
    return {"missing": BAD_ARG, "dir": str(d), "empty": str(e)}


def candidates():
    """全部规范脚本（根级 + 族目录 + 分层）中的非 bpy CLI 候选。"""
    try:
        import registry
        paths = registry.script_paths(HERE)
    except Exception:  # noqa: BLE001
        paths = sorted(HERE.glob("*.py"))
    out = []
    for f in sorted(paths):
        try:
            body = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "import bpy" in body or "argparse" not in body[:3000]:
            continue
        out.append(f)
    return out


def probe(f: Path, arg: str = BAD_ARG, axis: str = "missing"):
    try:
        r = run_capture(py_argv(f, arg), cwd=str(ROOT), timeout=25)
    except subprocess.TimeoutExpired:
        return {"file": f.name, "axis": axis, "kind": "timeout", "detail": ">25s 未退出"}
    err = r.stderr or ""
    if "Traceback (most recent call last)" in err:
        last = [l for l in err.strip().splitlines() if l.strip()][-1]
        return {"file": f.name, "axis": axis, "kind": "traceback", "detail": last[:160], "rc": r.returncode}
    if r.returncode not in (0, 1, 2):
        return {"file": f.name, "axis": axis, "kind": "bad-rc", "detail": f"rc={r.returncode}"}
    return None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="与基线比较，新增即 rc=1")
    ap.add_argument("--json", metavar="PATH")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--prune", action="store_true", help="用本次结果重写基线（只该在清零后跑）")
    ap.add_argument("--axis", choices=["all", "missing", "dir", "empty"], default="all")
    a = ap.parse_args(argv)

    cands = candidates()
    with tempfile.TemporaryDirectory() as td:
        axes = _axes(Path(td))
        if a.axis != "all":
            axes = {a.axis: axes[a.axis]}
        jobs = [(f, arg, ax) for f in cands for ax, arg in axes.items()]
        found = []
        with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
            for r in ex.map(lambda j: probe(j[0], j[1], j[2]), jobs):
                if r:
                    found.append(r)

    print(f"fuzz：扫 {len(cands)} 个脚本 × {len(axes)} 轴 = {len(jobs)} 次，崩溃 {len(found)} 个")
    for x in sorted(found, key=lambda y: (y["axis"], y["file"])):
        print(f"  [{x['axis']:7s}] {x['file']:32s} {x['detail']}")

    if a.json:
        write_json(Path(a.json), {"scanned": len(cands), "axes": list(axes),
                                  "found": found}, indent=1)

    cur = {f"{Path(x['file']).stem}:{x['axis']}" for x in found}
    if a.prune:
        from diagnostics.experiment import fuzz_baseline
        body = ("FROZEN = {\n" + "".join(f"    {n!r},\n" for n in sorted(cur)) + "}") if cur \
            else "FROZEN = {}   # 2026-12-12 清零留哨兵：三轴全绿，不是漏写"
        src = pathlib.Path(fuzz_baseline.__file__).read_text(encoding="utf-8")
        pathlib.Path(fuzz_baseline.__file__).write_text(
            src.split("FROZEN =")[0] + body + "\n", encoding="utf-8")
        print(f"fuzz/prune：基线写成 {len(cur)} 条")
        return 0

    if a.check:
        from diagnostics.experiment import fuzz_baseline
        frozen = set(fuzz_baseline.FROZEN)
        new, gone = sorted(cur - frozen), sorted(frozen - cur)
        if gone:
            print(f"· 基线可收紧 {len(gone)} 条：" + " ".join(gone[:10]))
        if new:
            print("× 新增崩溃：" + " ".join(new))
            return 1
        print(f"fuzz/check：新增 0 / 存量 {len(frozen)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
