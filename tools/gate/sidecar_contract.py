# -*- coding: utf-8 -*-
"""pose_sidecar/v1 的归一化入口：legacy 与 spec 只在这里定义“相机/朝向长什么样”。

为什么单独一层：`shot_turnaround` 与 `shot_engine` 都能写 sidecar，但一个写
`cams[view] = 16 floats`，一个写 `cams[view] = {ortho_scale,loc,matrix}`。
baseline 的 view_signature 如果直接吃原始结构，同一个机位会因为“写法不同”而签名不同。
本模块只做纯数据归一化，不 import bpy，便于单测和侧读。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

_AXIS = {"+X": (1.0, 0.0, 0.0), "-X": (-1.0, 0.0, 0.0),
         "+Y": (0.0, 1.0, 0.0), "-Y": (0.0, -1.0, 0.0)}


def axis_vec(raw, default=(0.0, -1.0, 0.0)):
    """+X/-X/+Y/-Y → 单位向量；未知值回退 default，不抛给渲染循环。"""
    return _AXIS.get(str(raw or "").strip().upper(), default)


def normalize_front_dir(value):
    """只保留水平轴；返回 3 个 round(6) 的 float，判不出返回 None。"""
    if not isinstance(value, (list, tuple)) or len(value) < 2:
        return None
    try:
        x, y = float(value[0]), float(value[1])
    except (TypeError, ValueError):
        return None
    if abs(x) < 1e-6 and abs(y) < 1e-6:
        return None
    if abs(x) >= abs(y):
        return [1.0 if x > 0 else -1.0, 0.0, 0.0]
    return [0.0, 1.0 if y > 0 else -1.0, 0.0]


def front_source_kind(raw):
    """把描述性 front_source 收成稳定枚举，供消费端判断来源而不解析字符串。

    只做分类，不改变原始 front_source；未知来源保留 unknown，避免假装知道。
    """
    s = str(raw or "").strip().lower()
    if s == "manual_override" or s.startswith("manual"):
        return "manual_override"
    if s.startswith("spec("):
        return "spec"
    if s.startswith("rig("):
        return "rig"
    if s.startswith("obj_facing"):
        return "obj_facing"
    if s.startswith("default"):
        return "default"
    return "unknown"


def normalize_cams(cams):
    """把 legacy 矩阵列表与 spec 具名 dict 都收成 `{view: [16 floats]}`。

    具名 dict 允许带 matrix / matrix_world / loc / ortho_scale；只取矩阵，
    因为 baseline 的 view_signature 只需要“机位是否同一”，展示参数另放 cams_meta。
    非法/缺矩阵的项丢弃，避免半截结构混进哈希。
    """
    if not isinstance(cams, dict):
        return {}
    out = {}
    for view, value in cams.items():
        mat = value.get("matrix") if isinstance(value, dict) else value
        if not isinstance(mat, (list, tuple)) or len(mat) != 16:
            continue
        try:
            out[str(view)] = [round(float(x), 6) for x in mat]
        except (TypeError, ValueError):
            continue
    return out
