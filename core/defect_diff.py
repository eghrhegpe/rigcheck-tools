# -*- coding: utf-8 -*-
"""缺陷差分诊断（纯逻辑，不 import bpy）：静态基线 vs 动画逐帧。

口径：缺陷用稳定键标识，值为连续严重度（越小越严重，如两面质心间距/接缝余量）。
 - baseline    静态姿态已有缺陷
 - persistent  静态已有、动画中仍存在的缺陷
 - introduced  静态没有、动画中出现的缺陷
 - worsened    静态已有、动画中同一键严重度变差超过 worsen_tol
 - resolved    静态有、整段动画中再未出现的缺陷
静态缺陷与动画缺陷分开归因，避免把资产旧缺陷算成动作新增。
"""
from __future__ import annotations


def diff_defects(base, cur, worsen_tol=0.002):
    """单帧差分：base/cur 为 {缺陷键: 严重度}，返回计数与键集合。"""
    base = dict(base or {})
    cur = dict(cur or {})
    bk, ck = set(base), set(cur)
    persistent = bk & ck
    introduced = ck - bk
    resolved = bk - ck
    worsened = {k for k in persistent if cur[k] < base[k] - worsen_tol}
    return {
        "baseline": len(bk),
        "animated": len(ck),
        "persistent": len(persistent),
        "introduced": len(introduced),
        "worsened": len(worsened),
        "resolved": len(resolved),
        "persistent_keys": persistent,
        "introduced_keys": introduced,
        "worsened_keys": worsened,
        "resolved_keys": resolved,
    }


def summarize_history(base, frames, worsen_tol=0.002):
    """整段动画差分：持久/新增/消失按并集，加重按任意帧触发过的键。"""
    base = dict(base or {})
    bk = set(base)
    animated_union = set()
    worsened_union = set()
    for cur in frames:
        cur = dict(cur or {})
        ck = set(cur)
        animated_union |= ck
        worsened_union |= {k for k in (bk & ck)
                           if cur[k] < base[k] - worsen_tol}
    return {
        "baseline": len(bk),
        "persistent": len(bk & animated_union),
        "introduced": len(animated_union - bk),
        "worsened": len(worsened_union),
        "resolved": len(bk - animated_union),
    }
