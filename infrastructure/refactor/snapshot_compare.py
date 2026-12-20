#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""snapshot_compare.py — 统一旧/新快照脚本的对比外壳。

约定快照脚本接口：

    python3 <snapshot.py> <repo_root> <out.pkl>

脚本在指定 checkout 上运行并把纯 Python 结构（dict/list/标量）写入 pickle。
本工具在旧 worktree 与新工作副本上各跑一次，逐键比较并报告差异。

用法：
  python3 infrastructure/refactor/snapshot_compare.py \
      --old-root /tmp/anim_old_xxx --new-root . --script /tmp/uv_snapshot.py
"""
from __future__ import annotations

import argparse
import pickle
import subprocess
import sys
import tempfile
from pathlib import Path


class SnapshotError(RuntimeError):
    """快照脚本执行或产物读取失败。"""


def _run_snapshot(script: Path, root: Path, out_path: Path, timeout: int):
    if str(Path(__file__).resolve().parents[2]) not in sys.path:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from proc_io import py_argv, run_capture
    cmd = py_argv(script, root, out_path)
    try:
        proc = run_capture(cmd, cwd=str(root), timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SnapshotError(f"运行快照脚本失败 ({root}): {exc}") from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise SnapshotError(
            f"快照脚本退出码 {proc.returncode} ({root}): {detail[-800:]}")
    if not out_path.is_file():
        raise SnapshotError(f"快照脚本未生成 {out_path.name} ({root})")
    try:
        with out_path.open("rb") as fh:
            return pickle.load(fh)
    except (OSError, EOFError, pickle.PickleError) as exc:
        raise SnapshotError(f"读取快照 pickle 失败 ({root}): {exc}") from exc


def _short(value, limit: int = 160) -> str:
    text = repr(value)
    return text if len(text) <= limit else text[:limit] + "..."


def _values_equal(a, b) -> bool:
    try:
        result = a == b
        return bool(result)
    except Exception:
        return _short(a, 10000) == _short(b, 10000)


def compare_values(old, new, path: str = "$") -> list[str]:
    """返回差异描述列表；空列表表示逐值一致。"""
    if type(old) is not type(new):
        return [f"{path}: 类型不同 old={type(old).__name__} new={type(new).__name__}"]
    if isinstance(old, dict):
        diffs = []
        old_keys, new_keys = set(old), set(new)
        if old_keys != new_keys:
            missing = sorted(map(str, old_keys - new_keys))
            extra = sorted(map(str, new_keys - old_keys))
            diffs.append(f"{path}: 键集合不同 missing={missing} extra={extra}")
        for key in sorted(old_keys & new_keys, key=lambda k: str(k)):
            diffs.extend(compare_values(old[key], new[key], f"{path}.{key}"))
        return diffs
    if isinstance(old, (list, tuple)):
        if len(old) != len(new):
            return [f"{path}: 长度不同 old={len(old)} new={len(new)}"]
        diffs = []
        for idx, (a, b) in enumerate(zip(old, new)):
            diffs.extend(compare_values(a, b, f"{path}[{idx}]"))
        return diffs
    if not _values_equal(old, new):
        return [f"{path}: old={_short(old)} new={_short(new)}"]
    return []


def run_compare(script: Path, old_root: Path, new_root: Path, timeout: int = 300):
    if not script.is_file():
        raise SnapshotError(f"快照脚本不存在: {script}")
    if not old_root.is_dir() or not new_root.is_dir():
        raise SnapshotError("--old-root / --new-root 必须是存在的目录")
    with tempfile.TemporaryDirectory(prefix="refactor_snapshot_") as td:
        tmp = Path(td)
        old_data = _run_snapshot(script, old_root.resolve(), tmp / "old.pkl", timeout)
        new_data = _run_snapshot(script, new_root.resolve(), tmp / "new.pkl", timeout)
    return compare_values(old_data, new_data)


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="对比旧/新 checkout 的确定性快照")
    p.add_argument("--old-root", required=True, help="旧版 worktree / checkout 根目录")
    p.add_argument("--new-root", default=".", help="新版 checkout 根目录，默认当前目录")
    p.add_argument("--script", required=True, help="快照脚本（root out.pkl 两参）")
    p.add_argument("--timeout", type=int, default=300, help="单次运行超时秒数")
    return p


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        diffs = run_compare(Path(args.script), Path(args.old_root),
                            Path(args.new_root), args.timeout)
    except SnapshotError as exc:
        print(f"snapshot_compare: error: {exc}", file=sys.stderr)
        return 1
    if diffs:
        print(f"snapshot_compare: DIFF ({len(diffs)} 处)")
        for line in diffs[:40]:
            print("  - " + line)
        if len(diffs) > 40:
            print(f"  ... 其余 {len(diffs) - 40} 处省略")
        return 1
    print("snapshot_compare: EQUAL")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
