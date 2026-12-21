# -*- coding: utf-8 -*-
"""core/pose_state.py — 检测链统一的姿态状态保护层（L0，仅 stdlib，不直接 import bpy）。

检测器可以临时摆骨来量形变/出图，但不能改变被检测资产的动画语义：
`sweep`、`bind_audit`、G6 特写、切面取证都会把目标骨临时切成 XYZ 欧拉；
如果退出时（正常返回、异常、清姿态本身失败）不恢复 `rotation_mode`，后续读取
四元数 Action 通道会静默全 0。这里集中提供唯一的 capture / restore / guard 实现，
各调用点只传自己的清姿态与刷新回调，不再各自维护一套恢复逻辑。
"""
from __future__ import annotations

from contextlib import contextmanager


def _iter_named_pose_bones(arm):
    """兼容真实 bpy collection 与单测里的 dict 假骨架（假骨未必带 .name）。"""
    bones = arm.pose.bones
    if isinstance(bones, dict):
        return ((getattr(pb, "name", k), pb) for k, pb in bones.items())
    return ((pb.name, pb) for pb in bones)


def capture_rotation_modes(arm):
    """记录每根 pose bone 当前的 rotation_mode，返回 {骨名: 模式}。"""
    return {name: pb.rotation_mode for name, pb in _iter_named_pose_bones(arm)}


def restore_rotation_modes(arm, modes, flush=None):
    """按捕获表恢复 rotation_mode；缺失骨名忽略，恢复后再调用 flush（可空）。"""
    for name, pb in _iter_named_pose_bones(arm):
        mode = (modes or {}).get(name)
        if mode and pb.rotation_mode != mode:
            pb.rotation_mode = mode
    if flush is not None:
        flush()

@contextmanager
def preserve_pose_state(arm, clear=None, flush=None):
    """保护一段临时摆姿态/测量/取证代码的退出路径。

    进入时捕获 rotation_mode；退出时**无条件**先执行 clear(arm)（若有），再恢复模式，
    最后 flush()（若有）。clear 或业务代码抛异常都不会跳过模式恢复；原异常继续传播。
    """
    modes = capture_rotation_modes(arm)
    try:
        yield modes
    finally:
        try:
            if clear is not None:
                clear(arm)
        finally:
            try:
                restore_rotation_modes(arm, modes)
            finally:
                if flush is not None:
                    flush()
