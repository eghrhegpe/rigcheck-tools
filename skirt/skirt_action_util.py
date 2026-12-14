"""skirt_action_util.py — 分层 action（Blender 5.x）的 fcurve 取用，唯一实现

背景（2026-12-14）：`skirt_blend_actions` 与 `skirt_bridge_edges` 各抄了一份 8 行
`fcurves_of`；两件都是「拿别人的 baked 修正当输入」的实验，一旦口径分叉（一个
遍历 slots、一个不遍历），同一个 action 会读出不同的曲线条数，混合权重就悄悄错。
族内凡是「手动遍历 layers/strips/slots 拿 fcurve」的地方都走这里。

不做 4.x 兜底：这两件只跑 5.x 工作件。4.x 的 `act.fcurves` 直读在 `anim/anim_min.channels`
（那边是 dump 口径，不是本件语义），不要混用。
"""
from __future__ import annotations


def fcurves_of(act):
    """action → [fcurve]（按 layer/strip/slot 顺序展平，含 channelbag 为空时跳过）。"""
    out = []
    for lay in act.layers:
        for st in lay.strips:
            for slot in act.slots:
                cb = st.channelbag(slot)
                if cb:
                    out += list(cb.fcurves)
    return out
