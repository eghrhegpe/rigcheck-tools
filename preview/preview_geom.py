# -*- coding: utf-8 -*-
"""preview_geom.py — 预览机位的纯几何（无 bpy/mathutils），供 preview_parts 与测试共用。

约定：forward = 相机朝向；相机位置 = center - forward * dist。
front = 模型正面方向（+Y / -Y / +X / -X / +Z / -Z），默认按上轴给出：
  up=Z → front +Y（Blender 人物常见）；up=Y → front +X；up=X → front +Y。
side = up × front（与两者都垂直），用来补侧面视图，防"只看正背漏侧"。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

def _unit(v):
    n = sum(x * x for x in v) ** 0.5 or 1.0
    return tuple(x / n for x in v)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _signed(axis, sign):
    i = {"X": 0, "Y": 1, "Z": 2}[axis]
    v = [0.0, 0.0, 0.0]; v[i] = 1.0 if sign == "+" else -1.0
    return tuple(v)


DEF_FRONT = {"Z": "+Y", "Y": "+X", "X": "+Y"}


def view_dirs(up, front=""):
    f = front or DEF_FRONT.get(up, "+Y")
    fv = _signed(f[1], f[0])
    upv = _signed(up, "+")
    side = _cross(upv, fv)
    fd = tuple(-x for x in fv)
    q = _unit(tuple(fd[i] * 0.72 + side[i] * 0.66 + upv[i] * 0.12 for i in range(3)))
    return {"front": fd, "back": fv, "side": side, "q34": q}
