# -*- coding: utf-8 -*-
"""交付熔断：同一资产 + 同一代码 + 同一退出码连续 N 次，就拒绝再跑一次。

为什么需要：一次 deliver 约 5 分钟（拆件闸→结构闸→绑定→形变→动作），红了之后
人的第一反应往往是「再跑一次看看」。但代码一行没改，结果不会变，5 分钟又没了。
参考仓 hello-3dneko 的 CircuitBreaker 防的是付费 API 烧钱，这里防的是同一件事
换成时间维度——反复重跑同一失败。

键 = asset + 范围 + run.py 内容哈希 + 退出码。
  · 代码改了 → 哈希变 → 计数从零，正常流程完全不受影响
  · 换资产   → 新键，互不牵连
  · 同一件连续 3 次同 rc → 第 4 次启动前就拒绝，并指出「先改再跑」
  · 任一次成功 → 该资产全部计数清零
  · RIGCHECK_NO_FUSE=1 → 整条关掉（CI 与调试需要）

`--from/--to` 加进来以后**范围也是键的一部分**。没有它，`deliver --to gate`（rc=0）
会把全链 5 次失败攒下的计数一次清零——半程成功冒充整链成功，熔断被旁路。
成功清零也分两档：全链（`scope="full"`）通了清该资产全部范围，半程通了只清那一段。

状态落在 .rigcheck/deliver_fuse.json，原子写（tmp + replace）。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json, write_json  # noqa: E402
from paths_hash import file_digest  # noqa: E402

import json
import os
from pathlib import Path

LIMIT = 3
STATE_REL = Path(".rigcheck") / "deliver_fuse.json"


def code_hash(path) -> str:
    """被跑的那份代码的指纹。读不出来就给 'unknown'（宁可熔断失效，不要崩在检查上）。"""
    try:
        return file_digest(Path(path), "sha1", short=12)
    except OSError:
        return "unknown"


def _state_path(root) -> Path:
    return Path(root) / STATE_REL


def _load(root) -> dict:
    p = _state_path(root)
    if not p.is_file():
        return {}
    try:
        d = read_json(p)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(root, state: dict) -> None:
    p = _state_path(root)
    write_json(p, state, indent=1)


def disabled() -> bool:
    return os.environ.get("RIGCHECK_NO_FUSE") == "1"


def check(root, asset: str, chash: str, scope: str = "full",
          limit: int = LIMIT) -> tuple[bool, int]:
    """(能不能跑, 已连续失败次数)。同键计数 ≥ 上限就返回 False。"""
    if disabled():
        return True, 0
    ent = (_load(root).get(asset) or {}).get(scope) or {}
    n = int(ent.get("count") or 0)
    if ent.get("chash") != chash:
        return True, 0                     # 代码换过了，旧的失败不算数
    return n < limit, n


def record(root, asset: str, chash: str, rc: int, scope: str = "full",
           limit: int = LIMIT) -> int:
    """记一次结果，返回记完之后的计数。rc==0 清零；rc!=0 且 chash 相同则累加。

    清零分两档：`scope="full"` 通了说明这份代码在这个资产上没问题，清掉全部范围；
    半程（`--to gate` 之类）通了只清那一段——别的范围的失败还没被证明是误会。
    """
    if disabled():
        return 0
    st = _load(root)
    per = dict(st.get(asset) or {})
    if rc == 0:
        if scope == "full":
            st.pop(asset, None)
        else:
            per.pop(scope, None)
            if per:
                st[asset] = per
            else:
                st.pop(asset, None)
        _save(root, st)
        return 0
    ent = per.get(scope) or {}
    n = (int(ent.get("count") or 0) + 1) if ent.get("chash") == chash else 1
    per[scope] = {"chash": chash, "rc": rc, "count": n}
    st[asset] = per
    _save(root, st)
    return n


def explain(asset: str, n: int, chash: str, scope: str = "full",
            limit: int = LIMIT) -> str:
    where = "" if scope == "full" else f"（范围 {scope}；全链计数另算，别混）"
    return (f"{asset} 已经连续 {n} 次以同一个退出码失败{where}，run.py 的哈希仍是 {chash}——"
            f"代码没变，结果不会变。先改，或者 RIGCHECK_NO_FUSE=1 强制再跑"
            f"（上限 {limit}，状态在 .rigcheck/deliver_fuse.json）")
