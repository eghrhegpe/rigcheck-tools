# -*- coding: utf-8 -*-
"""target_pick.py — 浏览器检查件的「默认查哪一件」，从 `status.json` 派生（docs/1017）

浏览器检查件（`parts_tab_check` / `v3d_check` / `dimension_check` …）原来各自在 argparse 里
写死 `default="千恋万花-丛雨"`。这类写死的毛病和 `joints_symcheck` 的名单同源（docs/1016）：
**改名之后默认目标直接 404**，而检查本身没坏——于是人会去改那一个字符串，改完再次忘记
下一件。判据只许来自数据（docs/773 不变量 1「改名可跑」），选择目标也一样。

这里只提供**选择规则**，不提供具体名字：

- `first_multi_outfit`     第一件「≥2 套服装」的资产（多服装页面的主用例）
- `max_parts`              零件数最多的一件（parts 页覆盖最全）
- `multi_gen_single_outfit` 同一套服装有 ≥2 个生成源、且总共只有 ≤1 套服装（多生成源选择器）

「第一件」= `status.json` 里 `assets[]` 的顺序（`status_scan` 的输出顺序，稳定）。

**找不到就让调用方显式给 `--asset`**：宁可报一句「没法派生，请指定」，也不要猜一件去跑——
猜出来的绿比红更贵（`docs/1016` §一）。
"""
from __future__ import annotations

import json
from pathlib import Path

DEFAULT_ROOT = Path(__file__).resolve().parent.parent      # _rigcheck 的上一级 = 资产库根

PROFILES = {
    "first_multi_outfit": "第一件有 ≥2 套服装的资产（多服装页面主用例）",
    "max_parts": "零件数最多的一件（parts 页覆盖最全）",
    "multi_gen_single_outfit": "同一服装有 ≥2 生成源、且总共 ≤1 套服装（多生成源选择器）",
}


def _status_path(root) -> Path:
    root = Path(root)
    for cand in (root / "_rigcheck" / "reports" / "status.json", root / "reports" / "status.json"):
        if cand.is_file():
            return cand
    return root / "_rigcheck" / "reports" / "status.json"


def load(root=None):
    p = _status_path(root or DEFAULT_ROOT)
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [a for a in (doc.get("assets") or []) if isinstance(a, dict)]


def _outfits(a) -> list:
    outs = a.get("outfits") or []
    return [o.get("name") for o in outs if isinstance(o, dict) and o.get("name")]


def _parts(a) -> int:
    return sum(int(x.get("obj_count") or 0) for x in (a.get("obj_by_outfit") or [])
               if isinstance(x, dict))


def _gen_per_outfit(a) -> dict:
    per = {}
    for g in a.get("generations") or []:
        if isinstance(g, dict):
            per[g.get("outfit")] = per.get(g.get("outfit"), 0) + 1
    return per


def pick(profile: str, root=None) -> str:
    """按 `profile` 从 status 派生默认资产名；派生不出就抛 SystemExit（让调用方显式指定）。"""
    if profile not in PROFILES:
        raise SystemExit(f"未知 profile {profile!r}；可用：{'、'.join(PROFILES)}")
    assets = load(root)
    if not assets:
        raise SystemExit(f"没读到 status.json（{_status_path(root or DEFAULT_ROOT)}）——"
                         "无法派生默认资产，请显式指定 --asset")
    if profile == "first_multi_outfit":
        hit = next((a for a in assets if len(_outfits(a)) >= 2), None)
    elif profile == "max_parts":
        hit = max(assets, key=_parts) if any(_parts(a) for a in assets) else None
    else:                                      # multi_gen_single_outfit
        hit = next((a for a in assets
                    if len(_outfits(a)) <= 1 and max(_gen_per_outfit(a).values() or [0]) >= 2), None)
    if hit is None:
        raise SystemExit(f"status.json 里没有满足「{PROFILES[profile]}」的资产——"
                         "请显式指定 --asset，别让检查件自己猜")
    return hit.get("dir")


if __name__ == "__main__":
    import sys
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    for prof in (sys.argv[1:] or list(PROFILES)):
        print(f"{prof:26s} → {pick(prof)}   （{PROFILES[prof]}）")
