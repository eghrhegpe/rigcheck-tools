# -*- coding: utf-8 -*-
"""Blender 轴脚本共用启动：主臂/主网格、rest 世界坐标、包围高度与 part 属性数组。"""
from __future__ import annotations


def load_axis_scene():
    """按 `blender -b <src.blend> -P script.py -- <dst.blend>` 约定返回启动上下文。

    返回 `(dst, rig, mesh, me, V, n, H, lo, part)`：
    `V` 为 rest 世界坐标 float64 (N,3)（与 `rest_world_array` 逐位一致），
    `H/lo` 为 Z 向高度/最低点，`part` 为首个 `part*` 属性整数数组（没有则 None）。
    """
    import bpy
    import numpy as np
    from core.cli import payload
    from core.eval import rest_world_array

    dst = payload()[0]
    rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    mesh = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
    me = mesh.data
    V = rest_world_array(mesh)
    n = len(V)
    H = float(V[:, 2].max() - V[:, 2].min())
    lo = float(V[:, 2].min())
    part = None
    for a in me.attributes:
        if a.name.startswith("part"):
            pa = a.data
            part = np.array([pa[i].value for i in range(len(V))])
            break
    return dst, rig, mesh, me, V, n, H, lo, part
