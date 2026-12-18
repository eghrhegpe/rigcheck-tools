"""core/mesh_scan.py — 权重体检常用的网格/边/主导骨扫描。"""
from __future__ import annotations


def mesh_edges(me):
    """Blender Mesh 的边索引表：返回 (M,2) int64 ndarray（共享读取，避免各脚本手抄边表推导式）。"""
    import numpy as np
    ed = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", ed)
    return ed.reshape(-1, 2)


def edge_adjacency(edges, n=None, as_set=False):
    """边索引序列 → 无向邻接表。

    n=None 返回 `{vi: [nb...]}`（as_set=True 时值为 set），只含实际出现于边表的顶点；
    给 n 时返回长度 n 的 list-of-lists，孤立顶点为空表。调用方读取一律用 `.get` 或
    确保下端索引在范围内；本函数不做排序、去重之外的任何拓扑加权。
    """
    adj = [[] for _ in range(n)] if n is not None else {}
    if n is None:
        for a, b in edges:
            a, b = int(a), int(b)
            if as_set:
                adj.setdefault(a, set()).add(b)
                adj.setdefault(b, set()).add(a)
            else:
                adj.setdefault(a, []).append(b)
                adj.setdefault(b, []).append(a)
    else:
        for a, b in edges:
            a, b = int(a), int(b)
            adj[a].append(b)
            adj[b].append(a)
    return adj


def weighted_edge_adjacency(edges, weights, n=None):
    """带权无向邻接表：{vi: [(nb, w), ...]} 或 n 指定时 list-of-lists。

    边索引与权重一一对应；节点与权重统一转 int/float，保持 Dijkstra 调用方口径。
    """
    adj = [[] for _ in range(n)] if n is not None else {}
    if n is None:
        for (a, b), w in zip(edges, weights):
            a, b, w = int(a), int(b), float(w)
            adj.setdefault(a, []).append((b, w))
            adj.setdefault(b, []).append((a, w))
    else:
        for (a, b), w in zip(edges, weights):
            a, b, w = int(a), int(b), float(w)
            adj[a].append((b, w))
            adj[b].append((a, w))
    return adj


def mesh_adjacency(me, n=None, as_set=False):
    """Blender Mesh 的无向邻接表；内部复用 mesh_edges，避免各脚本手写边循环。"""
    return edge_adjacency(mesh_edges(me), n=n, as_set=as_set)


def mesh_dom_scan(ob):
    """返回 (me, n, co, ed, names, dom)：rest 坐标、边索引与主导骨。"""
    import numpy as np
    from riglib import rest_coords
    from weight.weight_util import dominant, group_names
    me = ob.data
    n = len(me.vertices)
    co = rest_coords(ob)
    ed = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    names = group_names(ob)
    dom = dominant(names, me.vertices)
    return me, n, co, ed, names, dom
