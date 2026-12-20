# -*- coding: utf-8 -*-
"""uv_weld_topology.py — 增量缝焊的角点对解析、拓扑校验、测地环与连通分量原语。"""
from __future__ import annotations

import numpy as np

from tools.uv.uv_facade_attr import facade_attr


import collections


_REQUIRED = object()


def _raise_missing_required(name, keys, cfg):
    """按 CPython 原生 TypeError 文案报告旧签名必填参数缺失。"""
    missing = [k for k in keys if cfg[k] is _REQUIRED]
    if not missing:
        return
    if len(missing) == 1:
        count, quoted = "1 required positional argument", "'%s'" % missing[0]
    else:
        count = "%d required positional arguments" % len(missing)
        quoted = " and ".join("'%s'" % k for k in missing)
    raise TypeError("%s() missing %s: %s" % (name, count, quoted))


def resolve_corner_pairs(F, FT, cut_edges):
    """把 3D 无向边集合解析为 UV 角点对 [(vertex, vt_a, vt_b), ...]。

    只接受恰好两个面共享的切口边；两侧对应端点的 vt 不同才成为待焊对。
    """
    edge_faces = collections.defaultdict(list)
    for fi, f in enumerate(F):
        m = len(f)
        for k in range(m):
            a, b = int(f[k]), int(f[(k + 1) % m])
            key = (a, b) if a < b else (b, a)
            if fi not in edge_faces[key]:
                edge_faces[key].append(fi)
    out = []
    seen = set()
    for e in cut_edges:
        a, b = int(e[0]), int(e[1])
        key = (a, b) if a < b else (b, a)
        fs = edge_faces.get(key, ())
        if len(fs) != 2:
            continue
        maps = []
        for fi in fs:
            f = [int(x) for x in F[fi]]
            t = [int(x) for x in FT[fi]]
            maps.append({v: vt for v, vt in zip(f, t)})
        for v in key:
            ta, tb = maps[0].get(v), maps[1].get(v)
            if ta is None or tb is None or ta == tb:
                continue
            if ta > tb:
                ta, tb = tb, ta
            rec = (v, int(ta), int(tb))
            if rec not in seen:
                seen.add(rec)
                out.append(rec)
    return out


def _union_find(n):
    """委托 core.topo.UnionFind（并查集唯一实现，list 空间 rb→ra）。"""
    from core.topo import UnionFind
    return UnionFind(n).pair()


def _pairs_vt(pairs):
    """归一化 pairs 为 [(vt_a, vt_b), ...]；兼容 (v, a, b) 与 (a, b)。"""
    out = []
    for p in pairs or ():
        if len(p) == 3:
            _, a, b = p
        elif len(p) == 2:
            a, b = p
        else:
            raise ValueError("seam pair must be (v, vt_a, vt_b) or (vt_a, vt_b)")
        a, b = int(a), int(b)
        if a != b:
            out.append((a, b))
    return out


def simulate_weld_topology(F, FT, pairs):
    """模拟 vt 合并后的 UV 拓扑可行性。

    检查：面不退化（合并后仍 ≥3 个不同 vt）、UV 边最多两面（非流形拒绝）、
    连通分量边界环数与欧拉示性数（仅报告/拦截非盘面异常）。不修改输入。
    """
    n_vt = 0
    for ft in FT:
        for t in ft:
            if int(t) >= n_vt:
                n_vt = int(t) + 1
    for p in pairs or ():
        for t in (p[-2], p[-1]):
            if int(t) >= n_vt:
                n_vt = int(t) + 1
    find, union = facade_attr("tools.uv.uv_incremental_weld", "_union_find", _union_find)(n_vt)
    for a, b in _pairs_vt(pairs):
        union(a, b)
    merged = [[find(int(t)) for t in ft] for ft in FT]
    deg_faces = []
    uv_edge_faces = collections.defaultdict(set)
    for fi, ft in enumerate(merged):
        if len(set(ft)) < 3 or len(ft) < 3:
            deg_faces.append(fi)
            continue
        for k in range(len(ft)):
            a, b = ft[k], ft[(k + 1) % len(ft)]
            if a == b:
                deg_faces.append(fi)
                continue
            key = (a, b) if a < b else (b, a)
            uv_edge_faces[key].add(fi)
    nonman_edges = sorted(k for k, fs in uv_edge_faces.items() if len(fs) > 2)
    # 边界边：只被一个面使用的 UV 边；按顶点连成边界环
    b_adj = collections.defaultdict(set)
    for (a, b), fs in uv_edge_faces.items():
        if len(fs) == 1:
            b_adj[a].add(b)
            b_adj[b].add(a)
    seen_v, loops, bad_loops = set(), 0, 0
    for v in list(b_adj):
        if v in seen_v:
            continue
        stack = [v]
        seen_v.add(v)
        n_edges = 0
        deg = collections.Counter()
        while stack:
            x = stack.pop()
            deg[len(b_adj[x])] += 1
            if len(b_adj[x]) != 2:
                bad_loops += 1
            for y in b_adj[x]:
                n_edges += 1
                if y not in seen_v:
                    seen_v.add(y)
                    stack.append(y)
        loops += 1
    # 只针对涉及 seam 的连通分量做欧拉数报告（全局 χ 对多岛意义有限）
    seam_roots = set()
    for a, b in _pairs_vt(pairs):
        seam_roots.add(find(a))
    all_nodes = set()
    for ft in merged:
        for t in ft:
            all_nodes.add(t)
    comp_faces = collections.defaultdict(list)
    for fi, ft in enumerate(merged):
        r = find(int(ft[0]))
        comp_faces[r].append(fi)
    euler = {}
    for r, fids in comp_faces.items():
        nodes = set()
        edges = set()
        for fi in fids:
            ft = merged[fi]
            nodes.update(ft)
            for k in range(len(ft)):
                a, b = ft[k], ft[(k + 1) % len(ft)]
                if a != b:
                    edges.add((a, b) if a < b else (b, a))
        euler[str(r)] = {"faces": len(fids), "verts": len(nodes), "edges": len(edges),
                         "euler": len(nodes) - len(edges) + len(fids)}
    ok = not deg_faces and not nonman_edges
    reason = ""
    if deg_faces:
        reason = "degenerate_face"
    elif nonman_edges:
        reason = "nonmanifold_uv_edge"
    return {
        "ok": bool(ok), "reason": reason,
        "degenerate_faces": deg_faces, "nonmanifold_edges": nonman_edges[:32],
        "nonmanifold_edge_count": len(nonman_edges),
        "boundary_loops": loops, "bad_boundary_loops": bad_loops,
        "euler_by_component": euler, "seam_component_roots": sorted(int(x) for x in seam_roots),
    }


def _vt_adjacency(F, FT):
    adj = collections.defaultdict(set)
    for ft in FT:
        m = len(ft)
        for k in range(m):
            a, b = int(ft[k]), int(ft[(k + 1) % m])
            if a != b:
                adj[a].add(b)
                adj[b].add(a)
    return adj


def region_geodesic_rings(F, FT, seed_vts, rings):
    """从 seed_vts 沿 UV 角点边 BFS 取 rings 环闭包；rings=None 返回全图 vt，0 只含 seed。"""
    adj = _vt_adjacency(F, FT)
    nodes = set(adj.keys())
    if rings is None:
        return sorted(nodes)
    rings = max(0, int(rings))
    dist = {int(s): 0 for s in seed_vts if int(s) in nodes}
    q = collections.deque(dist)
    while q:
        x = q.popleft()
        if dist[x] >= rings:
            continue
        for y in adj[x]:
            if y not in dist:
                dist[y] = dist[x] + 1
                q.append(y)
    return sorted(dist)


def _vt_components(F, FT, n_vt):
    """UV 角点连通分量标签（沿三角/多边形边共享），返回 (comp_of_vt, comp_vts)。"""
    adj = _vt_adjacency(F, FT)
    comp = [-1] * n_vt
    groups = []
    for v in sorted(adj.keys()):
        if comp[v] != -1:
            continue
        cid = len(groups)
        stack = [v]
        comp[v] = cid
        nodes = []
        while stack:
            x = stack.pop()
            nodes.append(x)
            for y in adj[x]:
                if comp[y] == -1:
                    comp[y] = cid
                    stack.append(y)
        groups.append(nodes)
    return comp, groups


def _seam_component_groups(comp, pairs2):
    """把跨 UV 连通分量的切口对按共享分量分成独立接缝组。"""
    adj = collections.defaultdict(set)
    for a, b in pairs2:
        ca, cb = comp[a], comp[b]
        if ca == cb:
            continue
        adj[ca].add(cb)
        adj[cb].add(ca)
    seen = set()
    out = []
    for c in sorted(adj):
        if c in seen:
            continue
        stack = [c]
        seen.add(c)
        grp = []
        while stack:
            x = stack.pop()
            grp.append(x)
            for y in adj[x]:
                if y not in seen:
                    seen.add(y)
                    stack.append(y)
        out.append(sorted(grp))
    return out
