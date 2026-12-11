# -*- coding: utf-8 -*-
"""weld_remap.py — 顶点焊映射的纯 Python 实现（不 import bpy，供工具与测试共用）。

两种口径必须分开：

- `round4_remap`：项目权威口径（docs/1069）。坐标 `round(v, 4)` 当键，同键即焊；
  看的是「四舍五入后是不是同一格」，不是距离。
- `distance_remap`：仅作对照/反例测试用。两点距离 ≤ tol 即焊；`bmesh.remove_doubles`
  就是这个语义。两者在量化格边界上会给出不同结果，不能互相替代。

生产工具只用 `round4_remap_obj`；`distance_remap` 只出现在 `test_weld_remap.py`。
"""
import math

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import weld_key


def round4_remap_obj(path):
    """读 OBJ 的 `v` 行，返回 (顶点数, 1-based remap, 焊后顶点数)。"""
    qmap, remap = {}, {}
    n = 0
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line.startswith("v "):
                continue
            p = line.split()
            n += 1
            key = weld_key(float(p[1]), float(p[2]), float(p[3]))
            if key in qmap:
                remap[n] = qmap[key]
            else:
                qmap[key] = n
                remap[n] = n
    return n, remap, len(qmap)


def round4_remap(verts):
    """0-based 顶点列表 → 0-based remap 列表（代表序号）与焊后数。"""
    qmap, remap = {}, []
    for i, (x, y, z) in enumerate(verts):
        key = weld_key(x, y, z)
        if key in qmap:
            remap.append(qmap[key])
        else:
            qmap[key] = i
            remap.append(i)
    return remap, len(qmap)


def distance_remap(verts, tol):
    """0-based 顶点列表 → 0-based remap 列表与焊后数；仅对照测试用。

    O(n²) 只适合小样本；生产路径不要用。距离 ≤ tol 合并，语义对齐
    `bmesh.ops.remove_doubles(dist=tol)`。
    """
    parent = list(range(len(verts)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    tol2 = tol * tol
    for i in range(len(verts)):
        for j in range(i + 1, len(verts)):
            dx = verts[i][0] - verts[j][0]
            dy = verts[i][1] - verts[j][1]
            dz = verts[i][2] - verts[j][2]
            if dx * dx + dy * dy + dz * dz <= tol2:
                union(i, j)
    remap = [find(i) for i in range(len(verts))]
    return remap, len({find(i) for i in range(len(verts))})
