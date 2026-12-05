# -*- coding: utf-8 -*-
"""tripo_pipeline.py — Tripo 线的「每人一件」差异点，唯一实现是 `configs/tripo_pipeline.json`

为什么单独一个文件（docs/1015）：这些差异**不是配置自由度，是事实**——某件的源 blend 叫
`matsuri_tripo_afraid.blend`、Rig 前缀是 `Matsuri`、旧件落在 `绑定成品/` 而不是 `.work/`、
小春的 502 refit 图打包前要重链接。事实该住在数据里，住在代码里就会在改名/加服装时
**静默失效**（跑得通、不报错，只是不再覆盖新资产），docs/772 那次改名就是靠人搜一遍过的。

判据反过来也成立：`toollint` 规则 25（`hardcoded-asset-name`）不许脚本里出现资产名，
于是「新资产进线」的动作变成**在这里加一行**，而不是去两个脚本里各抄一份表。

两个脚本只读取自己那一段（`anim` / `sym`），互不干扰：丛雨那 5 件有 `anim` 段，其中
4 件才有 `sym` 段——段缺就是「这件的这一腿没跑」，不是错。
"""
from __future__ import annotations

import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parent / "configs" / "tripo_pipeline.json"


def load(path: Path | None = None) -> dict:
    """asset 目录名 → {"anim": {...}, "sym": {...}}（缺段即无该腿）。"""
    p = Path(path) if path else CONFIG
    doc = json.loads(p.read_text(encoding="utf-8"))
    assets = doc.get("assets")
    if not isinstance(assets, dict):
        raise SystemExit(f"{p} 里没有 assets 段——这条线的差异点表丢了，别猜，去补数据")
    return assets


def section(name: str, path: Path | None = None) -> dict:
    """只要带 `name` 段的资产（`anim` / `sym`），用于「可用资产」提示与 `cfg()` 校验。"""
    return {k: v[name] for k, v in load(path).items()
            if isinstance(v, dict) and isinstance(v.get(name), dict)}


def cfg(asset: str, name: str, path: Path | None = None) -> dict:
    got = section(name, path)
    if asset not in got:
        raise SystemExit(f"未知资产 {asset!r}（{name} 腿）；可用：{'、'.join(sorted(got))}")
    return got[asset]


if __name__ == "__main__":
    # 排查用：不带参数就打印两腿的资产清单（名字只在数据里，代码里没有）
    import sys

    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # 打印含 → 的中文，管道下按 GBK 会抛（docs/143 修复 #6）

    for leg in ("anim", "sym"):
        print(f"{leg}: {len(section(leg))} 件")
    if len(sys.argv) > 1:
        print(json.dumps(cfg(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "anim"),
                         ensure_ascii=False, indent=2))
