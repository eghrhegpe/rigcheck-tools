# -*- coding: utf-8 -*-
"""tools/part/target_pick.py — 浏览器检查件的「默认查哪一件」，从 `status.json` 派生（docs/1017）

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
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import read_json  # noqa: E402
from paths_hash import REPO_ROOT  # noqa: E402

import json
import os
from pathlib import Path

DEFAULT_ROOT = REPO_ROOT      # 统一解析主仓根（标准布局 / 同级 worktree）
ENV_ROOT = "RIGCHECK_ROOT"                                 # 换工作目录/换工程时显式指定

PROFILES = {
    "first_multi_outfit": "第一件有 ≥2 套服装的资产（多服装页面主用例）",
    "max_parts": "零件数最多的一件（parts 页覆盖最全）",
    "multi_gen_single_outfit": "同一服装有 ≥2 生成源、且总共 ≤1 套服装（多生成源选择器）",
}


def find_root(start=None, max_up: int = 6):
    """找资产库根，顺序固定：`RIGCHECK_ROOT` → 脚本所在库 → 从 cwd 往上找。

    - 第一顺位是**显式**（换工程/换盘符的唯一正确做法）；
    - 第二顺位是「工具仓住在库里」：`<lib>/_rigcheck/target_pick.py` → `<lib>` 有 status 就用它，
      这样从任意 cwd 调用（CI、计划任务、别的目录）都落在同一个库，不会因为 cwd 换库；
    - 第三顺位才是 cwd 向上：工具仓被单独 checkout、正对另一个库干活时的用法。
    找不到返回 None，由调用方报错并列出「找过哪」——不猜。
    """
    env = os.environ.get(ENV_ROOT)
    if env:
        return Path(env)
    if start is None and _has_status(DEFAULT_ROOT):
        return DEFAULT_ROOT
    p = Path(start or os.getcwd()).resolve()
    for _ in range(max_up):
        if _has_status(p):
            return p
        if p.parent == p:
            break
        p = p.parent
    return None


def _has_status(root: Path) -> bool:
    from paths_hash import tool_repo_root
    return ((tool_repo_root(root) / "reports" / "status.json").is_file()
            or (Path(root) / "reports" / "status.json").is_file())


def _status_path(root) -> Path:
    from paths_hash import tool_repo_root
    root = Path(root)
    tool = tool_repo_root(root)
    for cand in (tool / "reports" / "status.json",
                 root / "reports" / "status.json",
                 root / "_rigcheck" / "reports" / "status.json"):
        if cand.is_file():
            return cand
    return tool / "reports" / "status.json"


def load(root=None):
    p = _status_path(root or find_root() or DEFAULT_ROOT)
    try:
        doc = read_json(p)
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
    """按 `profile` 从 status 派生默认资产名；派生不出/有并列就抛 SystemExit（不猜）。"""
    if profile not in PROFILES:
        raise SystemExit(f"未知 profile {profile!r}；可用：{'、'.join(PROFILES)}")
    assets = load(root)
    if not assets:
        looked = root if root else (find_root(), DEFAULT_ROOT)
        raise SystemExit(f"没读到 status.json（找过：{looked}）——"
                         f"无法派生默认资产，请显式 `--asset <资产目录名>`，或设 {ENV_ROOT}=<资产库根>")
    if profile == "first_multi_outfit":
        hit = next((a for a in assets if len(_outfits(a)) >= 2), None)
    elif profile == "max_parts":
        # 并列 = 歧义，不许用「取第一个」把它糊过去（改数据时会让默认目标无声漂移）
        best = max((_parts(a) for a in assets), default=0)
        tops = [a for a in assets if best and _parts(a) == best]
        if len(tops) > 1:
            raise SystemExit("零件数并列最多：" + "、".join(a.get("dir") for a in tops) +
                             " —— 有歧义，请显式 `--asset`")
        hit = tops[0] if tops else None
    else:                                      # multi_gen_single_outfit
        hit = next((a for a in assets
                    if len(_outfits(a)) <= 1 and max(_gen_per_outfit(a).values() or [0]) >= 2), None)
    if hit is None:
        raise SystemExit(f"status.json 里没有满足「{PROFILES[profile]}」的资产——"
                         "请显式指定 --asset，别让检查件自己猜")
    return hit.get("dir")


def explain(profile: str, root=None) -> str:
    """给人看的一行：选谁、为什么、有没有候选并列（换库后第一件事就是跑它）。"""
    assets = load(root)
    chosen = pick(profile, root)
    if profile == "first_multi_outfit":
        n = sum(1 for a in assets if len(_outfits(a)) >= 2)
        why = f"assets[] 顺序里第一件 ≥2 服装（共 {n} 件满足）"
    elif profile == "max_parts":
        why = f"分件数最大（{_parts(next(a for a in assets if a.get('dir') == chosen))} 件）"
    else:
        why = "≤1 套服装且同服装 ≥2 生成源"
    return f"{profile:24s} → {chosen}   [{why}]"


if __name__ == "__main__":
    import sys
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    print(f"root={find_root() or DEFAULT_ROOT}（{ENV_ROOT} 可覆盖）")
    for prof in (sys.argv[1:] or list(PROFILES)):
        print(explain(prof))
