"""core/anim_tracks.py — 循环动作的 NLA 轨添加共用实现。"""
from __future__ import annotations


def add_nla_tracks(arm, tracks):
    """为 (action, 帧数) 列表各加一条循环 NLA 轨。"""
    for act, cyc in tracks:
        track = arm.animation_data.nla_tracks.new()
        track.name = act.name
        strip = track.strips.new(name=act.name, start=1, action=act)
        strip.action_frame_start = 1
        strip.action_frame_end = cyc + 1
