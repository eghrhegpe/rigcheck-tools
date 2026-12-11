# -*- coding: utf-8 -*-
"""交付熔断：同一资产 + 同一代码 + 同一退出码连续 N 次，就拒绝再跑一次。

为什么需要：一次 deliver 约 5 分钟（拆件闸→结构闸→绑定→形变→动作），红了之后
人的第一反应往往是「再跑一次看看」。但代码一行没改，结果不会变，5 分钟又没了。
参考仓 hello-3dneko 的 CircuitBreaker 防的是付费 API 烧钱，这里防的是同一件事
换成时间维度——反复重跑同一失败。

键 = asset + run.py 内容哈希 + 退出码。
  · 代码改了 → 哈希变 → 计数从零，正常流程完全不受影响
  · 换资产   → 新键，互不牵连
  · 同一件连续 3 次同 rc → 第 4 次启动前就拒绝，并指出「先改再跑」
  · 任一次成功 → 该资产全部计数清零
  · RIGCHECK_NO_FUSE=1 → 整条关掉（CI 与调试需要）

状态落在 .rigcheck/deliver_fuse.json，原子写（tmp + replace）。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

LIMIT = 3
STATE_REL = Path(".rigcheck") / "deliver_fuse.json"


def code_hash(path) -> str:
    """被跑的那份代码的指纹。读不出来就给 'unknown'（宁可熔断失效，不要崩在检查上）。"""
    try:
        return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:12]
    except OSError:
        return "unknown"


def _state_path(root) -> Path:
    return Path(root) / STATE_REL


def _load(root) -> dict:
    p = _state_path(root)
    if not p.is_file():
        return {}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(root, state: dict) -> None:
    p = _state_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def disabled() -> bool:
    return os.environ.get("RIGCHECK_NO_FUSE") == "1"


def check(root, asset: str, chash: str, limit: int = LIMIT) -> tuple[bool, int]:
    """(能不能跑, 已连续失败次数)。同键计数 ≥ 上限就返回 False。"""
    if disabled():
        return True, 0
    ent = _load(root).get(asset) or {}
    n = int(ent.get("count") or 0)
    if ent.get("chash") != chash:
        return True, 0                     # 代码换过了，旧的失败不算数
    return n < limit, n


def record(root, asset: str, chash: str, rc: int, limit: int = LIMIT) -> int:
    """记一次结果，返回记完之后的计数。rc==0 清零；rc!=0 且 chash 相同则累加。"""
    if disabled():
        return 0
    st = _load(root)
    if rc == 0:
        st.pop(asset, None)
        _save(root, st)
        return 0
    ent = st.get(asset) or {}
    n = (int(ent.get("count") or 0) + 1) if ent.get("chash") == chash else 1
    st[asset] = {"chash": chash, "rc": rc, "count": n}
    _save(root, st)
    return n


def explain(asset: str, n: int, chash: str, limit: int = LIMIT) -> str:
    return (f"{asset} 已经连续 {n} 次以同一个退出码失败，run.py 的哈希仍是 {chash}——"
            f"代码没变，结果不会变。先改，或者 RIGCHECK_NO_FUSE=1 强制再跑"
            f"（上限 {limit}，状态在 .rigcheck/deliver_fuse.json）")
