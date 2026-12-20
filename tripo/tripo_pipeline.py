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
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402
from paths_hash import is_tool_repo_root  # noqa: E402

import json
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "configs" / "tripo_pipeline.json"


def load(path: Path | None = None) -> dict:
    """asset 目录名 → {"anim": {...}, "sym": {...}}（缺段即无该腿）。"""
    p = Path(path) if path else CONFIG
    doc = read_json(p)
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


def _config_path(root=None) -> Path:
    """`<root>/_rigcheck/configs/tripo_pipeline.json` 优先，其次工具仓自带那份。

    跨工程时 config 跟着库走：换一个库就该读那个库的表，而不是实现脚本所在库的表。
    """
    if root is not None:
        cand = Path(root)
        if is_tool_repo_root(cand):
            cand = cand / "configs" / "tripo_pipeline.json"
        else:
            cand = cand / "_rigcheck" / "configs" / "tripo_pipeline.json"
        if cand.is_file():
            return cand
    return CONFIG


def drift(root=None) -> list:
    """config 里有、`status.json` 里没有的资产键 = 改名/删件后**静默不跑**的那一腿。

    跨工程最阴的一种失效：脚本按 `--asset <全名>` 取配置，旧键永远不会被读到，
    于是那件资产「看起来在表里、其实每次都被跳过」——不报错，也没有读数。
    """
    keys = set(load(_config_path(root)))
    try:
        from tools.part import target_pick
        dirs = {a.get("dir") for a in target_pick.load(root or Path(__file__).resolve().parent.parent.parent)}
    except Exception:
        return []
    if not dirs:
        return []                       # 没有快照就无从判断，跳过（不误红）
    return sorted(keys - dirs)


if __name__ == "__main__":
    # 排查用：不带参数就打印两腿的资产清单（名字只在数据里，代码里没有）
    import sys

    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # 打印含 → 的中文，管道下按 GBK 会抛（docs/143 修复 #6）

    for leg in ("anim", "sym"):
        print(f"{leg}: {len(section(leg))} 件")
    if len(sys.argv) > 1:
        print(json.dumps(cfg(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "anim"),
                         ensure_ascii=False, indent=2))
