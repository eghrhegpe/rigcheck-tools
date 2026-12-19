"""tools/geometry/topology.py — 1 环邻接与「邻接本身可不可信」。零 bpy，纯 numpy。

只把**共边**的面算 1 环邻面（只共顶点的不算）。同时记下三类会让邻接失效的边/面：

  boundary_edges    —— 只挂 1 个面的边（开口片）
  nonmanifold_edges —— 挂 3 个及以上面的边（T 形交汇 / 叠面）
  rest_degenerate   —— rest 面积过小的面，法线方向本来就不可靠

这些不是报错，是让下游知道「这一块的邻接关系不能拿来判反目」。
"""
from __future__ import annotations

import numpy as np


def edge_pairs(tri):
    """每条边 → 两侧面号。返回 (ea, eb, manifold_mask, boundary_count, nonmanifold_count)。

    ea/eb 只对**恰好两个面**的边给出配对；边界边与非流形边不参与反目比较。
    """
    tri = np.asarray(tri)
    e = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]], axis=0)
    fi = np.concatenate([np.arange(len(tri))] * 3)
    key = np.sort(e, axis=1)
    order = np.lexsort((key[:, 1], key[:, 0]))
    key = key[order]
    fi = fi[order]
    same = np.all(key[1:] == key[:-1], axis=1)
    # 每条唯一边起点
    start = np.concatenate([[True], ~same])
    idx = np.flatnonzero(start)
    counts = np.diff(np.concatenate([idx, [len(key)]]))

    ea, eb = [], []
    boundary = nonmanifold = 0
    for k, c in enumerate(counts):
        s = idx[k]
        if c == 1:
            boundary += 1
        elif c == 2:
            ea.append(fi[s])
            eb.append(fi[s + 1])
        else:
            nonmanifold += 1
    return (np.array(ea, dtype=np.int64), np.array(eb, dtype=np.int64),
            boundary, nonmanifold)


def build(tri, rest_area, rest_area_min_mm2=0.5):
    """装配拓扑包：配对索引 + 边界/非流形计数 + rest 退化面。"""
    ea, eb, nb, nm = edge_pairs(tri)
    return {
        "pairs": (ea, eb),
        "boundary_edges": int(nb),
        "nonmanifold_edges": int(nm),
        "rest_degenerate": np.asarray(rest_area) < float(rest_area_min_mm2),
        "n_faces": int(len(tri)),
    }


def components(seed_mask, pairs, n_faces):
    """把被标记的面按共边连通合并成区域。返回 [(cluster_id, [face,...]), ...]。"""
    ea, eb = pairs
    adj_from, adj_to = np.concatenate([ea, eb]), np.concatenate([eb, ea])
    keep = seed_mask[adj_from] | seed_mask[adj_to]
    order = np.argsort(adj_from[keep], kind="stable")
    adj_from, adj_to = adj_from[keep][order], adj_to[keep][order]
    bounds = np.searchsorted(adj_from, np.arange(n_faces + 1))

    seen = np.zeros(n_faces, dtype=bool)
    out = []
    cid = 0
    for f in np.flatnonzero(seed_mask):
        if seen[f]:
            continue
        stack = [int(f)]
        seen[f] = True
        members = []
        while stack:
            u = stack.pop()
            members.append(u)
            for w in adj_to[adj_from[bounds[u]]:bounds[u + 1]]:
                w = int(w)
                if not seen[w]:
                    seen[w] = True
                    stack.append(w)
        out.append((cid, sorted(members)))
        cid += 1
    return out
