# -*- coding: utf-8 -*-
"""视图命名唯一契约（2026-12-08）。

内部标准：front / left / right / back / q34。
外部旧名一律经 normalize_view() 清洗；禁止各工具自己维护 _ALIAS。
"""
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


def order(names) -> list:
    """按标准顺序排；q34 末尾；未知名按字典序附后。"""
    ns = {normalize_view(n) for n in names}
    return ([v for v in CANONICAL if v in ns] +
            sorted(ns - set(CANONICAL)))


def require_pair(names, pair=("left", "right")):
    """返回缺失的标准视图；用于 C3 等需要成对视图的检查，不让它静默 na。"""
    ns = set(normalize_view(n) for n in names)
    return [p for p in pair if p not in ns]
