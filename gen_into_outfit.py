# -*- coding: utf-8 -*-
"""gen_into_outfit.py — 单服装资产的 `生成源（…）/` 落回服装层（2026-12-03）。

**为什么**：`layout_audit` 的 A2 判据是「资产已有服装层，生成源还堆在资产根」。
实测 12 个资产里有 4 个（蕾娜 / 樱花云-所长 / 百可花 / 静羽-心愿）是这种形状，
根因是它们建的时候还没有「服装层」这个概念，后来加了层却没人回头搬。
不搬的代价很具体：网盘同步、发布拷贝都是以**服装**为单位的，
生成源留在根上就永远跟着全资产走，一件和服要带上别人家的生成件。

**只搬单服装资产**：两个以上服装时，`生成源（tripo3d-p2）` 属于哪件要靠 token 认，
认不出就是 `_待分线（无服装token）` 的事——那是人要拍的板，脚本不猜（同丛雨既有约定）。

**账**：整目录搬迁记目录级键（`资产/生成源（x）/` → `资产/服装/生成源（x）/`），
一条覆盖整个子树；`status_scan` 的历史路径解析因此不用逐文件记账。

用法：
    python gen_into_outfit.py D:\\GameDev\\assets-3d-model            # 干跑
    python gen_into_outfit.py D:\\GameDev\\assets-3d-model --write    # 落盘
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import slots
from rigcheck_util import ledger_path, auto_bind_root  # 账本权威在 dist（2026-12-03）

GEN = slots.GEN_SRC          # `生成源` 前缀
REF = slots.REF              # `参考图`
LEDGER = "archived"


def outfit_dirs(asset_dir: Path) -> list[Path]:
    """服装层 = 含 `参考图/` 的子目录（与 layout_audit 同口径，不看名字）。

    `_待分线（无服装token）` 这类工作区不含 参考图/，自然不算服装，免得把生成源搬进去。
    """
    return sorted(p for p in asset_dir.iterdir()
                  if p.is_dir() and (p / REF).is_dir())


def gen_dirs(asset_dir: Path) -> list[Path]:
    return sorted(p for p in asset_dir.iterdir()
                  if p.is_dir() and p.name.startswith(GEN))


def plan(asset_dir: Path) -> list[tuple[Path, Path]]:
    """返回 [(源, 目标)]；单服装才给计划，多服装/零服装一律空表（不猜）。"""
    outfits = outfit_dirs(asset_dir)
    if len(outfits) != 1:
        return []
    od = outfits[0]
    out = []
    for g in gen_dirs(asset_dir):
        dst = od / g.name
        if dst.exists():          # 冲突不覆盖：目标已有一份，留给人看
            continue
        out.append((g, dst))
    return out


def apply(asset_dir: Path, moves: list[tuple[Path, Path]]) -> int:
    aj = ledger_path(asset_dir, auto_bind_root(asset_dir.parent))   # 账本可能在 dist
    if not aj.is_file():
        return 0
    data = json.loads(aj.read_text(encoding="utf-8"))
    arch = data.setdefault("files", {}).setdefault(LEDGER, {})
    n = 0
    for src, dst in moves:
        shutil.move(str(src), str(dst))
        arch.setdefault(f"{asset_dir.name}/{src.relative_to(asset_dir).as_posix()}/",
                        f"{asset_dir.name}/{dst.relative_to(asset_dir).as_posix()}/")
        n += 1
    if n:
        aj.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                      encoding="utf-8", newline="\n")
    return n


def run(root: Path, write: bool) -> int:
    total = 0
    bind_root = auto_bind_root(root)
    for ad in sorted(root.iterdir()):
        if not ad.is_dir() or not ledger_path(ad, bind_root).is_file():
            continue
        moves = plan(ad)
        for src, dst in moves:
            print(f"  {ad.name}: {src.name}/ -> {dst.relative_to(ad).as_posix()}/")
        if write and moves:
            total += apply(ad, moves)
        elif not write:
            total += len(moves)
    print(f"{'已搬' if write else '待搬'}目录 {total} 个")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="单服装资产的生成源降到服装层")
    ap.add_argument("root", help="资产树根")
    ap.add_argument("--write", action="store_true", help="落盘（默认干跑）")
    a = ap.parse_args(argv)
    return run(Path(a.root), a.write)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main))
