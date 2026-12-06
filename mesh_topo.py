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


def union_find(n):
    """返回 (find, union)；路径折半 + 挂根，find/union 本体在 rigcheck_util（唯一实现）。"""
    from rigcheck_util import uf_find, uf_union

    parent = list(range(n))
    find = lambda x: uf_find(parent, int(x))

    def union(a, b):
        ra, rb = find(a), find(b)
        uf_union(parent, ra, rb)
        return ra != rb

    return find, union


def component_labels(n, edges):
    """每点的连通块根索引（int64 数组）。"""
    import numpy as np          # 只有这个函数要 numpy；pmx_peek 等裸 python 工具不该被拖上

    find, union = union_find(n)
    for a, b in edges:
        union(a, b)
    return np.array([find(i) for i in range(n)], dtype=np.int64)


def list_union_find(n):
    """已知键 0..n-1 的数组并查集；根归并方向 parent[ra]=rb（与 lazy 版一致）。

    给「先收集角键、再统一 union」的调用方（uv_peek 的 UV 岛标签）用：键连续时
    比 lazy 字典少一次 setdefault/哈希，且不把 `while parent[a] != a` 抄到调用方。
    """
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    return find, union


def lazy_union_find():
    """边发现式的并查集：键集合事先不知道（UV 角键、面角索引都是边扫边建的）。

    `pmx_peek._uv_islands_range` / `uv_conncomp_probe.uv_islands_in_faces` / `uv_peek`
    各抄过一遍 `parent = {}` + `setdefault(a, a)` + 路径折半。返回 `(find, union, count)`，
    `count()` 就是「有多少个连通块」——旧代码里那句 `len({find(x) for x in parent})`。
    """
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
        return ra != rb

    def count():
        return len({find(k) for k in parent})

    return find, union, count
