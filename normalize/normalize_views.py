# -*- coding: utf-8 -*-
"""normalize_views.py — 三视图按视角拆名，合集挪去 整件三视图/（2026-12-03）。

图生 3D 要的是**拆开、同姿势、最多 4 张**的单视图，合集图（`三视图.png`）只能给人看。
但文件名现在五花八门：`front.png` / `正面.png` / `左视图.png` / `朝武芳乃_T姿势_side.png`。
这里只做两件机械事：

1. `三视图输入源/` 里逐张判视角词，改成规范名 `front|left|right|back|tpose.<ext>`；
2. 合集（名字含「三视图」或 sheet）挪到同服装的 `整件三视图/`，并把它从 refs.views 摘掉
   —— 合集当输入是错的，判据 N2 也这么判。

同视角撞名（两张都像 front）时不覆盖、不改 refs，只报冲突等人决定。
改完 refs.views 按盘上实际文件重建；每个动过的文件记一条账（文档可能引用过文件名）。

跑法：
    python normalize_views.py D:\\GameDev\\assets-3d-model           # 干跑
    python normalize_views.py D:\\GameDev\\assets-3d-model --write
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json, write_json  # noqa: E402

import json
import shutil
import sys
from pathlib import Path

from infrastructure.registry import slots
from core.cli import run_root_write
from rigcheck_util import ledger_path, auto_bind_root  # 账本权威在 dist（2026-12-03）
from tools.asset.ref_audit import SHEET, VIEW, _imgs

KEYS = ("front", "left", "right", "back", "tpose")


def _holders(ad: Path):
    """资产级参考图 + 每个服装层下的参考图。"""
    out = [ad] if (ad / slots.REF).is_dir() else []
    for d in sorted(ad.iterdir()):
        if d.is_dir() and not d.name.startswith((".", "_")) and (d / slots.REF).is_dir():
            out.append(d)
    return out
WORDS = {
    "tpose": ("tpose", "t-pose", "t姿势", "t姿态", "t姿"),
    "right": ("right", "右"),
    "left": ("left", "side", "左", "侧"),
    "back": ("back", "背", "后"),
    "front": ("front", "正", "前"),
}


def classify(name: str) -> str | None:
    """方向词优先于姿势词：`T姿势_front.png` 说的是正面 T 姿，归 front；
    只说姿势（`所长-T姿态.png`）才归 tpose。"""
    low = name.lower()
    if "三视图" in name or "sheet" in low:
        return "sheet"
    for key in ("right", "left", "back", "front", "tpose"):
        if any(w in low for w in WORDS[key]):
            return key
    if "t" in low.replace("-", "_").split("_"):
        return "tpose"
    return None


def run(root: Path, write: bool) -> int:
    moved = renamed = conflicts = 0
    for ad in sorted(root.iterdir()):
        if not ad.is_dir() or ad.name.startswith((".", "_")):
            continue
        aj = ledger_path(ad, auto_bind_root(root))   # 账本在 dist 时读回 dist（refs 仍资产相对）
        data = read_json(aj) if aj.is_file() else None
        for holder in _holders(ad):
            outfit = None if holder == ad else holder.name
            src = holder / slots.REF / VIEW
            if not src.is_dir():
                continue
            pics = _imgs(src)
            if not pics:
                continue
            print(f"== {ad.name}{'/' + outfit if outfit else '（资产级）'}")
            ledger = {}
            views: dict = {}
            for p in pics:
                key = classify(p.stem)
                if key is None:
                    print(f"   ? {p.name} 认不出视角词，原地不动")
                    conflicts += 1
                    continue
                if key == "sheet":
                    dst = holder / slots.REF / SHEET / p.name
                    print(f"   合集 {p.name} -> 整件三视图/")
                    if write:
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.move(str(p), str(dst))
                    moved += 1
                    old_rel = "/".join([x for x in (outfit, slots.REF, VIEW, p.name) if x])
                    new_rel = "/".join([x for x in (outfit, slots.REF, SHEET, p.name) if x])
                    ledger[f"{ad.name}/{old_rel}"] = f"{ad.name}/{new_rel}"
                    continue
                dst = p.with_name(f"{key}{p.suffix.lower()}")
                if dst.exists() and dst.name != p.name:
                    print(f"   ! {p.name} 想叫 {dst.name} 但已存在，跳过")
                    conflicts += 1
                    continue
                if dst.name != p.name:
                    print(f"   {p.name} -> {dst.name}")
                    if write:
                        p.rename(dst)
                    renamed += 1
                rel = "/".join([x for x in (outfit, slots.REF, VIEW, dst.name) if x])
                views[key] = rel
                if p.name != dst.name:
                    old_rel = "/".join([x for x in (outfit, slots.REF, VIEW, p.name) if x])
                    ledger[f"{ad.name}/{old_rel}"] = f"{ad.name}/{rel}"
            if not write or data is None:
                continue
            body = (data.setdefault("refs", {}).setdefault("outfits", {})
                    .setdefault(outfit or "", {}))
            if outfit:
                body["views"] = views
            else:
                data["refs"]["views"] = views
            if ledger:
                arch = data.setdefault("files", {}).setdefault("archived", {})
                for k, v in ledger.items():
                    arch.setdefault(k, v)
            shutil.copy2(aj, aj.with_suffix(".json.bak7"))
            write_json(aj, data, indent=2, newline=True)
    print(f"\n改名 {renamed} 张 / 合集挪走 {moved} 张 / 待人工 {conflicts} 处"
          if write else f"\n干跑：将改名 {renamed} 张、挪合集 {moved} 张、待人工 {conflicts} 处")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_root_write(run))
