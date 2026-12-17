# -*- coding: utf-8 -*-
"""uv_semantic_direction.py — 语义 UV 的方向场与方向约束 LSCM 求解器（通用版）。

从 v24_hair_direction/hair_common.py 与 dir_lscm.py 抽出的领域无关部分：
  - `build_growth_field`：在面上按根种子做 Dijkstra 测地距离，逐面取距离梯度方向；
    根种子默认取每个连通分量沿 `axis` 轴最大值往下 `top_frac`（头发/腿：axis=1），
    也可显式传入 `root_vertex_ids`（袖子肩端、头皮附着点等）。
  - `solve_dir_lscm`：局部共形残差 + λ 方向残差 (Du=0, Dv=g) + 根/梢两针锚定，
    只重排既有 chart 的岛内 UV，不新增切缝、不改 3D 几何/拓扑；返回全局顶点→UV。

依赖：numpy + scipy（仅求解器）；纯方向场也可在无 scipy 环境调用。
"""
import collections
import heapq
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402


def build_growth_field(V, F, face_ids, root_vertex_ids=None, axis=1, top_frac=0.015, fallback_dir=None):
    """Dijkstra 根→梢距离场与逐面方向 D（3D 单位向量）。

    返回 (s, D, sf, comps, seeds)：
      s[v] 顶点测地距离（非域内顶点 inf）；D[fi] 单位方向；sf[fi] 面平均距离；
      comps 连通分量顶点列表；seeds 根种子集合。
    默认根种子口径与 v24 hair 完全一致（每连通分量 axis 最大端 top_frac，axis=1 即 top 1.5cm）。
    """
    adj = collections.defaultdict(list)
    hf = sorted(int(x) for x in face_ids)
    for fi in hf:
        f = F[fi]
        n = len(f)
        for k in range(n):
            a, b = int(f[k]), int(f[(k + 1) % n])
            if a == b:
                continue
            L = float(np.linalg.norm(V[a] - V[b]))
            adj[a].append((b, L))
            adj[b].append((a, L))
    verts = set(adj.keys())
    seen = set()
    comps = []
    for v in verts:
        if v in seen:
            continue
        st = [v]
        comp = []
        seen.add(v)
        while st:
            x = st.pop()
            comp.append(x)
            for y, _ in adj[x]:
                if y not in seen:
                    seen.add(y)
                    st.append(y)
        comps.append(comp)
    s = np.full(len(V), np.inf)
    if root_vertex_ids is None:
        seeds = set()
        for comp in comps:
            vals = np.array([V[v, axis] for v in comp])
            vmax = vals.max()
            seeds.update(v for v in comp if V[v, axis] >= vmax - top_frac)
    else:
        seeds = set(int(v) for v in root_vertex_ids)
        missing = sorted(seeds - verts)
        if missing:
            raise ValueError("root_vertex_ids not in face domain: %s" % missing[:5])
        if not seeds:
            raise ValueError("root_vertex_ids is empty")
    pq = []
    for v in seeds:
        s[v] = 0.0
        heapq.heappush(pq, (0.0, v))
    while pq:
        d, u = heapq.heappop(pq)
        if d > s[u] + 1e-12:
            continue
        for v, L in adj[u]:
            nd = d + L
            if nd < s[v] - 1e-12:
                s[v] = nd
                heapq.heappush(pq, (nd, v))
    if fallback_dir is None:
        fb = np.zeros(3)
        fb[axis] = -1.0
    else:
        fb = np.asarray(fallback_dir, dtype=float)
        if np.linalg.norm(fb) > 0:
            fb = fb / np.linalg.norm(fb)
    D = {}
    sf = {}
    for fi in hf:
        f = F[fi]
        acc = np.zeros(3)
        area_sum = 0.0
        svals = np.array([s[int(v)] if np.isfinite(s[int(v)]) else 0.0 for v in f])
        for k in range(1, len(f) - 1):
            p0, p1, p2 = V[int(f[0])], V[int(f[k])], V[int(f[k + 1])]
            e1 = p1 - p0
            e2 = p2 - p0
            n = np.cross(e1, e2)
            ar = 0.5 * np.linalg.norm(n)
            if ar < 1e-14:
                continue
            M = np.array([[e1 @ e1, e1 @ e2], [e1 @ e2, e2 @ e2]])
            try:
                ab = np.linalg.solve(M, [svals[k] - svals[0], svals[k + 1] - svals[0]])
            except Exception:
                continue
            g = ab[0] * e1 + ab[1] * e2
            nn = np.cross(e1, e2)
            nn = nn / (np.linalg.norm(nn) + 1e-15)
            g = g - (g @ nn) * nn
            gn = np.linalg.norm(g)
            if gn > 1e-8:
                acc += ar * (g / gn)
                area_sum += ar
            else:
                dvec = fb - (fb @ nn) * nn
                dn = np.linalg.norm(dvec)
                if dn > 1e-8:
                    acc += ar * (dvec / dn)
                    area_sum += ar
        D[fi] = acc / (np.linalg.norm(acc) + 1e-15) if area_sum > 0 else fb.copy()
        sf[fi] = float(np.mean(svals))
    return s, D, sf, comps, seeds



def build_projected_direction_field(V, F, face_ids, direction):
    """把给定 3D 方向（如腿/袖轴向下方向）投影到每个面切平面并归一，得到平滑、可积的方向场。

    适用于封闭/宽筒状柱面（腿、袖）：相比「根种子测地距离梯度」在宽环上易出现环向偏转/漩涡，
    轴向投影场逐面平滑、是常量向量场的切向投影，更易被方向约束 LSCM 表达。
    面法向与 direction 平行（退化为零投影）时回退到原 direction，保证输出总是单位向量。
    """
    dv = np.asarray(direction, dtype=float)
    nrm = np.linalg.norm(dv)
    if nrm < 1e-12:
        raise ValueError("direction must be non-zero")
    dv = dv / nrm
    D = {}
    for fi in sorted(int(x) for x in face_ids):
        f = F[fi]
        p = [V[int(v)] for v in f]
        n_sum = np.zeros(3)
        for k in range(1, len(f) - 1):
            n_sum += np.cross(p[k] - p[0], p[k + 1] - p[0])
        ln = np.linalg.norm(n_sum)
        if ln < 1e-15:
            D[fi] = dv.copy()
            continue
        nn = n_sum / ln
        d = dv - (dv @ nn) * nn
        dn = np.linalg.norm(d)
        D[fi] = d / dn if dn > 1e-6 else dv.copy()
    return D

def solve_dir_lscm(V, F, faces, D_map, s, lam=1.0, g_target=0.72, pin_weight=50.0, target_v_scale=0.6,
                    corner_nodes=None):
    """解单 chart 的方向约束 LSCM；返回 dict(uv=节点→uv, vid, vertex_of_node, root, tip, slen, lam, g_target)。

    节点口径：
      - `corner_nodes=None`（默认）：每个 3D 顶点一个 UV 变量，对应 chart 内无内部 UV 缝（v24 头发原口径）。
      - `corner_nodes=FT`：按每面 UV 角点编号建变量，能表达 chart 内部被切开的 UV 缝（腿/袖筒等封闭柱面）。

    线性系统与 v24 A4 原实现逐项一致：
      r1 = ux - vy, r2 = uy + vx（权重 sqrt(area)）
      direction: Du=0, Dv=g_target（权重 sqrt(lam*area)）
      两针：root (u=0,v=0), tip (u=0,v=pin_weight*target_v_scale*slen)，权重 pin_weight。
    不修改输入几何/UV；无有效三角返回 None。
    """
    from scipy import sparse
    from scipy.sparse.linalg import spsolve
    faces = sorted(int(x) for x in faces)
    # 拓扑节点：默认每个 3D 顶点一个 UV 变量（chart 内无内部 UV 缝，头发 v24 口径）；
    # 若传入 corner_nodes（如 FT），则按 UV 角点编号建变量，可表达 chart 内部被切开的缝（腿/袖筒）。
    node_corners = {}
    node_vertex = {}
    for fi in faces:
        f = F[fi]
        if corner_nodes is None:
            nodes = [int(v) for v in f]
        else:
            ct = corner_nodes[fi]
            if len(ct) != len(f):
                raise ValueError('corner_nodes[%d] len mismatch' % fi)
            nodes = [int(t) for t in ct]
        node_corners[fi] = nodes
        for v, nd in zip(f, nodes):
            vv = int(v)
            if nd in node_vertex and node_vertex[nd] != vv:
                raise ValueError('UV node %d mapped to multiple 3D vertices' % nd)
            node_vertex[nd] = vv
    vid = sorted(node_vertex.keys())
    vmap = {v: i for i, v in enumerate(vid)}
    nv = len(vid)
    tris = []
    for fi in faces:
        f = F[fi]
        nodes = node_corners[fi]
        p = [V[int(v)] for v in f]
        Df = D_map[int(fi)]
        for k in range(1, len(f) - 1):
            p0, p1, p2 = p[0], p[k], p[k + 1]
            e1 = p1 - p0
            e2 = p2 - p0
            n = np.cross(e1, e2)
            A2 = np.linalg.norm(n)
            area = 0.5 * A2
            if area < 1e-14:
                continue
            nn = n / A2
            bx = e1 / (np.linalg.norm(e1) + 1e-15)
            by = np.cross(nn, bx)
            loc = np.array([[0., 0.], [e1 @ bx, e1 @ by], [e2 @ bx, e2 @ by]])
            dloc = np.array([Df @ bx, Df @ by])
            dn = np.linalg.norm(dloc)
            if dn < 1e-9:
                dloc = np.array([0., -1.])
            else:
                dloc = dloc / dn
            ids = [vmap[nodes[0]], vmap[nodes[k]], vmap[nodes[k + 1]]]
            tris.append((loc, area, dloc, ids))
    if not tris:
        return None
    rows = []
    cols = []
    vals = []
    rhs = []
    row = 0

    def add_entries(entries, b):
        nonlocal row
        for ccoef, val in entries:
            if abs(val) > 1e-15:
                rows.append(row)
                cols.append(ccoef)
                vals.append(val)
        rhs.append(b)
        row += 1

    for loc, area, dloc, ids in tris:
        (x0, y0), (x1, y1), (x2, y2) = loc
        gxs = [(y1 - y2) / (2 * area), (y2 - y0) / (2 * area), (y0 - y1) / (2 * area)]
        gys = [(x2 - x1) / (2 * area), (x0 - x2) / (2 * area), (x1 - x0) / (2 * area)]
        w = area ** 0.5
        ent = []
        for j in range(3):
            ent.append((ids[j], w * gxs[j]))
            ent.append((nv + ids[j], -w * gys[j]))
        add_entries(ent, 0.0)
        ent = []
        for j in range(3):
            ent.append((ids[j], w * gys[j]))
            ent.append((nv + ids[j], w * gxs[j]))
        add_entries(ent, 0.0)
        wd = (lam * area) ** 0.5
        dx, dy = dloc
        dg = [dx * gxs[j] + dy * gys[j] for j in range(3)]
        ent = [(ids[j], wd * dg[j]) for j in range(3)]
        add_entries(ent, 0.0)
        ent = [(nv + ids[j], wd * dg[j]) for j in range(3)]
        add_entries(ent, wd * g_target)
    verts_of_vid = np.array([node_vertex[t] for t in vid], dtype=int)
    svals = np.array([s[node_vertex[t]] for t in vid])
    svals = np.where(np.isfinite(svals), svals, V[verts_of_vid, 1] * -1 + 10)
    i_root = int(np.argmin(svals))
    i_tip = int(np.argmax(svals))
    if i_tip == i_root:
        i_tip = int(np.argmax(np.linalg.norm(V[verts_of_vid] - V[verts_of_vid[i_root]], axis=1)))
    slen = max(float(svals[i_tip] - svals[i_root]), 0.02)
    wpin = pin_weight
    add_entries([(i_root, wpin)], 0.0)
    add_entries([(nv + i_root, wpin)], 0.0)
    add_entries([(i_tip, wpin)], 0.0)
    add_entries([(nv + i_tip, wpin)], wpin * target_v_scale * slen)
    A = sparse.coo_matrix((vals, (rows, cols)), shape=(row, 2 * nv)).tocsr()
    b = np.array(rhs)
    H = (A.T @ A).tocsc()
    rhsvec = A.T @ b
    x = spsolve(H, rhsvec)
    if not np.all(np.isfinite(x)):
        return None
    uv = {vid[i]: np.array([x[i], x[nv + i]]) for i in range(nv)}
    return dict(uv=uv, vid=vid, vertex_of_node={t: node_vertex[t] for t in vid},
                root=vid[i_root], tip=vid[i_tip], slen=slen, lam=lam, g_target=g_target)