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

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core import topo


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
    """→ `(find, union)`；根挂向 parent[ra]=rb，与历史一致。"""
    return topo.UnionFind(n, root_of_a=True).pair()


def lazy_union_find():
    """→ `(find, union, count)`；未知键字典版，收在 core.topo。"""
    return topo.lazy_union_find()
