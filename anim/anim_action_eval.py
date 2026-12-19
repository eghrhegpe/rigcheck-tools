# -*- coding: utf-8 -*-
"""anim_action_eval.py — 真实动作探针共享的动作绑定与帧窗。

anim_probe（摘要读数）与 anim_defect_export（空间证据）此前各自维护：
  - NLA action→track 映射（存名字，不存 bpy wrapper）；
  - 逐 action 的 clear_pose + NLA 静音 + slot 绑定；
  - frame_range 取整与步长采样。
本模块把这三件事收为唯一实现，避免一条修复只落一个探针。本模块不写判词、不落盘。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))


def action_window(act, step=1):
    """返回 (帧列表, 起始帧, 结束帧)；frame_range 按整数四舍五入，step 至少为 1。"""
    f0, f1 = (int(round(x)) for x in act.frame_range)
    step = max(1, int(step))
    return list(range(f0, f1 + 1, step)), f0, f1


def prepare_action(arm, act, nla_map):
    """绑定一个 action 并清掉旧姿态：返回 solo_action 的 (in_nla, slot)。

    统一约束：clear_pose 必须 keep_mode=True（四元数动画不能被强改欧拉），
    NLA 动作只留所在 track，非 NLA 动作静音全部 track 后走 bind_action slot。
    """
    from riglib import clear_pose, solo_action

    clear_pose(arm, keep_mode=True)
    if getattr(arm, "animation_data", None) is None:
        arm.animation_data_create()
    return solo_action(arm, act, nla_map)
