# -*- coding: utf-8 -*-
"""tools/part/rename_ref_slots.py — 参考图分区改名 + 指针跟随 + 记账（2026-12-03）。

只做两件机械事，不改语义、不删图、不挪单张：
    参考图/原始立绘/  -> 参考图/权威源立绘/
    参考图/views/      -> 参考图/三视图输入源/

改名会打断历史文档里的精确路径（`X/参考图/原始立绘/y.png`），所以每改一个目录记一条
**目录级**账：`files.archived["资产/服装/参考图/原始立绘/"] = "资产/服装/参考图/权威源立绘/"`，
一条覆盖整棵子树（账本的前缀语义见 status_scan / test_archived_refs）。

asset.json 里 `refs` 的字符串值同步替换（asset 相对写法），改完 `files.archived` 补账。
备份 `.bak6`，`--write` 才动盘；干跑打印完整清单。

跑法：
    python tools/part/rename_ref_slots.py D:\\GameDev\\assets-3d-model            # 干跑
    python tools/part/rename_ref_slots.py D:\\GameDev\\assets-3d-model --write
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import read_json, write_json  # noqa: E402

import json
import shutil
import sys
from pathlib import Path

from infrastructure.registry import slots
from core.cli import run_root_write
from rigcheck_util import ledger_path, auto_bind_root  # 账本权威在 dist（2026-12-03）

RENAMES = [("原始立绘", "权威源立绘"), ("views", "三视图输入源")]


def _ref_dirs(ad: Path):
    """资产级参考图 + 每个服装层下的参考图。"""
    out = []
    if (ad / slots.REF).is_dir():
        out.append(ad)
    for d in sorted(ad.iterdir()):
        if d.is_dir() and not d.name.startswith((".", "_")) and (d / slots.REF).is_dir():
            out.append(d)
    return out


def _rewrite(node, old: str, new: str, stats: dict):
    if isinstance(node, dict):
        return {k: _rewrite(v, old, new, stats) for k, v in node.items()}
    if isinstance(node, list):
        return [_rewrite(v, old, new, stats) for v in node]
    if isinstance(node, str):
        pat = f"{slots.REF}/{old}/"
        if pat in node:
            stats["ptrs"] += 1
            return node.replace(pat, f"{slots.REF}/{new}/")
    return node


def run(root: Path, write: bool) -> int:
    dirs_moved = ptrs = ledgers = 0
    for ad in sorted(root.iterdir()):
        if not ad.is_dir() or ad.name.startswith((".", "_")):
            continue
        aj = ledger_path(ad, auto_bind_root(root))   # 账本在 dist 时读回 dist 写回 dist
        data = read_json(aj) if aj.is_file() else None
        todo = []
        for holder in _ref_dirs(ad):
            rel = "" if holder == ad else f"{holder.name}/"
            for old, new in RENAMES:
                src, dst = holder / slots.REF / old, holder / slots.REF / new
                if src.is_dir() and not dst.exists():
                    todo.append((holder, rel, old, new, src, dst))
        if not todo:
            continue
        print(f"== {ad.name}")
        for holder, rel, old, new, src, dst in todo:
            n = len([f for f in src.rglob('*') if f.is_file()])
            print(f"   {rel}{slots.REF}/{old}/ -> {rel}{slots.REF}/{new}/   {n} 文件")
            if not write:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            dirs_moved += 1
        if data is None:
            continue
        stats = {"ptrs": 0}
        for _, _, old, new, _, _ in todo:
            if data.get("refs"):
                data["refs"] = _rewrite(data["refs"], old, new, stats)
        arch = ((data.get("files") or {}).get("archived"))
        arch = dict(arch) if isinstance(arch, dict) else {}
        for _, rel, old, new, _, _ in todo:
            k = f"{ad.name}/{rel}{slots.REF}/{old}/"
            arch.setdefault(k, f"{ad.name}/{rel}{slots.REF}/{new}/")
            ledgers += 1
        if arch:
            data.setdefault("files", {})["archived"] = arch
        ptrs += stats["ptrs"]
        print(f"   refs 指针改写 {stats['ptrs']} 条；记账 {len(todo)} 条（目录级）")
        if write:
            shutil.copy2(aj, aj.with_suffix(".json.bak6"))
            write_json(aj, data, indent=2, newline=True)
    print(f"\n目录改名 {len([]) if not write else dirs_moved} 个；refs 指针 {ptrs} 条；记账 {ledgers} 条"
          if write else f"\n干跑：refs 指针 {ptrs} 条、记账 {ledgers} 条待写")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_root_write(run))
