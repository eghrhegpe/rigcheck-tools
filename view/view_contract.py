# -*- coding: utf-8 -*-
"""视图命名唯一契约（2026-12-08）。

内部标准：front / left / right / back / q34。
外部旧名一律经 normalize_view() 清洗；禁止各工具自己维护 _ALIAS。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
CANONICAL = ("front", "left", "right", "back", "q34")
# 旧三视图默认只保留 canonical 名；side 仅作为外部输入别名，不再出现在内部默认集合。
DEFAULT_VIEWS = ("front", "back", "right")
ALIASES = {
    "side": "right",
    "side_right": "right",
    "side_left": "left",
    "persp": "q34",
    "perspective": "q34",
    "34": "q34",
}


def normalize_view(name: str) -> str:
    """旧名 → 内部标准名；未知名原样返回（由调用方决定拒绝还是保留）。"""
    return ALIASES.get(str(name).strip().lower(), str(name).strip().lower())


def normalize_views(names) -> dict:
    """把 {旧名: value} 清洗成 {标准名: value}；撞名直接报错，不静默覆盖。"""
    out = {}
    for k, v in names.items():
        c = normalize_view(k)
        if c in out:
            raise ValueError("视图别名撞名：%s 和 %s 都归一成 %s" % (k, c, c))
        out[c] = v
    return out


def parse_views(spec, default=DEFAULT_VIEWS):
    """逗号分隔视角串 → (合法标准名列表, 未知原名列表)。

    空串给默认视图；未知视角（如拼写 frotn）必须返回 bad 由调用方拒跑，
    不再静默回落默认三视图把「请求了却没渲」伪装成正常产物。
    """
    raw = [x.strip() for x in str(spec or "").split(",") if x.strip()]
    if not raw:
        return list(default), []
    good, bad = [], []
    for orig in raw:
        n = normalize_view(orig)
        (good if n in CANONICAL else bad).append(n if n in CANONICAL else orig)
    return good, bad


def order(names) -> list:
    """按标准顺序排；q34 末尾；未知名按字典序附后。"""
    ns = {normalize_view(n) for n in names}
    return ([v for v in CANONICAL if v in ns] +
            sorted(ns - set(CANONICAL)))


def require_pair(names, pair=("left", "right")):
    """返回缺失的标准视图；用于 C3 等需要成对视图的检查，不让它静默 na。"""
    ns = set(normalize_view(n) for n in names)
    return [p for p in pair if p not in ns]
