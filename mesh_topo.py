# -*- coding: utf-8 -*-
"""mesh_topo.py — 网格拓扑的并查集（纯函数，不开 Blender）

同一段「parent 列表 + find 路径折半 + 逐边合并 + 取根」在 `geodesic_bind`、
`island_motion_bind`、`show_island` 各抄过一遍（`dupe_audit --min 10` 一簇三处）。
这里只提供两个口径：

    find, union = union_find(n)
    roots = component_labels(n, edges)     # 每点所属连通块的根索引（int64）

`component_labels` 就是「合并所有边再取根」，等价于三处的内联写法。
"""
from __future__ import annotations

import numpy as np


def union_find(n):
    """返回 (find, union)；路径折半 + 直接挂根，与旧实现逐字一致。"""
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(int(a)), find(int(b))
        if ra != rb:
            parent[rb] = ra
        return ra != rb

    return find, union


def component_labels(n, edges):
    """每点的连通块根索引（int64 数组）。"""
    find, union = union_find(n)
    for a, b in edges:
        union(a, b)
    return np.array([find(i) for i in range(n)], dtype=np.int64)
