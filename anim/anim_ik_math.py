# -*- coding: utf-8 -*-
"""anim_ik_math.py — 动画步态共享的纯数学内核（不依赖 bpy）。

walk/run 步态生成、clip_suite 的解析 IK 都从这里取：
  - GAIT_SPECS：walk/run 默认参数唯一表（禁止各文件再抄一份常量）
  - solve_knee：解析两骨 IK 的膝点计算（唯一几何解）
  - derive_pole：由脚骨朝向推导膝盖前向 pole（换骨架/脚骨反装不反关节）

只做三元向量算术，入参可用 tuple / list / numpy / mathutils.Vector，返回值统一 tuple。
"""
from __future__ import annotations

import math

# 步态参数唯一表：入口脚本只允许通过 --stride/--lift/--frames 显式覆盖。
GAIT_SPECS = {
    "walk": {"frames": 24, "stride": 0.22, "lift": 0.05, "stance": 0.6,
             "bob": 0.006, "arm": 16.0, "elbow": None,
             "report": "walk_ik.json", "read_tag": "WALK_READ", "action": "walk_ik"},
    "run": {"frames": 24, "stride": 0.26, "lift": 0.11, "stance": 0.40,
            "bob": 0.05, "arm": 32.0, "elbow": 70.0,
            "report": "run_ik.json", "read_tag": "RUN_READ", "action": "run_ik"},
}


def _v(x):
    return (float(x[0]), float(x[1]), float(x[2]))


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a):
    return math.sqrt(_dot(a, a))


def _unit(a):
    n = _norm(a)
    return None if n < 1e-12 else _mul(a, 1.0 / n)


def derive_pole(thigh_head, shin_head, foot_vec, fallback=(1.0, 0.0, 0.0)):
    """膝盖前向 pole = 脚骨向量正交投影到腿轴；退化时回退 fallback 再投影。

    与 clip_suite 原实现同口径：脚趾朝哪边膝盖就朝哪边，不硬写 +X。
    """
    hip, knee = _v(thigh_head), _v(shin_head)
    u = _unit(_sub(knee, hip))
    if u is None:
        u = (0.0, 0.0, -1.0)
    f = _v(foot_vec)
    p = _sub(f, _mul(u, _dot(f, u)))
    n = _norm(p)
    if n < 1e-6:
        fb = _v(fallback)
        p = _sub(fb, _mul(u, _dot(fb, u)))
        n = _norm(p)
        if n < 1e-6:
            return _unit((0.0, 0.0, 1.0)) or (0.0, 0.0, 1.0)
    return _mul(p, 1.0 / n)


def solve_knee(hip, ankle, l1, l2, pole, reach_ratio=0.998):
    """解析两骨 IK：返回膝点坐标 tuple；目标超出可达范围或退化返回 None。

    与旧 run.ik2 / clip_suite.two_bone_ik 同解，统一限制 d <= reach_ratio*(l1+l2)。
    """
    H, A = _v(hip), _v(ankle)
    V = _sub(A, H)
    d0 = _norm(V)
    if d0 < 1e-5:
        return None
    d = min(d0, (float(l1) + float(l2)) * float(reach_ratio))
    u = _mul(V, 1.0 / d0)
    x = (float(l1) * float(l1) - float(l2) * float(l2) + d * d) / (2.0 * d)
    h2 = float(l1) * float(l1) - x * x
    h = math.sqrt(max(h2, 0.0))
    p = _v(pole)
    perp = _sub(p, _mul(u, _dot(p, u)))
    pn = _norm(perp)
    if pn < 1e-4:
        fb = _sub((0.0, 0.0, 1.0), _mul(u, u[2]))
        pn = _norm(fb)
        perp = fb if pn >= 1e-4 else (1.0, 0.0, 0.0)
        pn = _norm(perp) or 1.0
    perp = _mul(perp, 1.0 / pn)
    return _add(_add(H, _mul(u, x)), _mul(perp, h))


def ankle_target(phase, stride, stance, lift, ground_z):
    """步态踝目标单源：返回 (x, z, planted)。

    phase∈[0,1)：支撑相从 +stride/2 线性后滑到 -stride/2（z=ground_z），
    摆动相抬弧前摆到 +stride/2（z=ground_z+lift*sin(pi*u)）。
    与 anim_clip_suite.ankle_traj / anim_ik_gait.target 原式等价。
    """
    p = float(phase) % 1.0
    st = min(max(float(stance), 1e-9), 1.0 - 1e-9)
    if p < st:
        k = p / st
        return float(stride) * (0.5 - k), float(ground_z), True
    k = (p - st) / (1.0 - st)
    return float(stride) * (-0.5 + k), float(ground_z) + float(lift) * math.sin(math.pi * k), False
