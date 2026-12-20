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

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402
from tools.uv import uv_params as _uv_params  # noqa: E402


_GROWTH_FIELD_DEFAULTS = {
    "root_vertex_ids": None, "axis": 1, "top_frac": 0.015, "fallback_dir": None,
}
_GROWTH_FIELD_LEGACY_KEYS = ("root_vertex_ids", "axis", "top_frac", "fallback_dir")
normalize_growth_field_params = _uv_params.make_param_normalizer(
    _GROWTH_FIELD_DEFAULTS, "build_growth_field")


def _domain_graph(V, F, hf):
    adj = collections.defaultdict(list)
    for fi in hf:
        f = F[fi]; n = len(f)
        for k in range(n):
            a, b = int(f[k]), int(f[(k + 1) % n])
            if a == b:
                continue
            L = float(np.linalg.norm(V[a] - V[b]))
            adj[a].append((b, L)); adj[b].append((a, L))
    return adj

def _graph_components(adj):
    seen = set(); comps = []
    for v in set(adj.keys()):
        if v in seen:
            continue
        st = [v]; comp = []; seen.add(v)
        while st:
            x = st.pop(); comp.append(x)
            for y, _ in adj[x]:
                if y not in seen:
                    seen.add(y); st.append(y)
        comps.append(comp)
    return comps

def _seed_vertices(V, comps, verts, cfg):
    root_vertex_ids = cfg["root_vertex_ids"]
    if root_vertex_ids is None:
        top_frac, axis = cfg["top_frac"], cfg["axis"]; seeds = set()
        for comp in comps:
            vmax = np.array([V[v, axis] for v in comp]).max()
            seeds.update(v for v in comp if V[v, axis] >= vmax - top_frac)
        return seeds
    seeds = set(int(v) for v in root_vertex_ids); missing = sorted(seeds - verts)
    if missing:
        raise ValueError("root_vertex_ids not in face domain: %s" % missing[:5])
    if not seeds:
        raise ValueError("root_vertex_ids is empty")
    return seeds

def _shortest_distances(V, adj, seeds):
    s = np.full(len(V), np.inf); pq = []
    for v in seeds:
        s[v] = 0.0; heapq.heappush(pq, (0.0, v))
    while pq:
        d, u = heapq.heappop(pq)
        if d > s[u] + 1e-12:
            continue
        for v, L in adj[u]:
            nd = d + L
            if nd < s[v] - 1e-12:
                s[v] = nd; heapq.heappush(pq, (nd, v))
    return s

def _fallback_direction(axis, fallback_dir):
    if fallback_dir is None:
        fb = np.zeros(3); fb[axis] = -1.0; return fb
    fb = np.asarray(fallback_dir, dtype=float); nrm = np.linalg.norm(fb)
    return fb / nrm if nrm > 0 else fb

def _triangle_gradient(p0, p1, p2, sv, fb):
    e1 = p1 - p0; e2 = p2 - p0
    ar = 0.5 * np.linalg.norm(np.cross(e1, e2))
    if ar < 1e-14:
        return None
    M = np.array([[e1 @ e1, e1 @ e2], [e1 @ e2, e2 @ e2]])
    try:
        ab = np.linalg.solve(M, [sv[0], sv[1]])
    except Exception:
        return None
    g = ab[0] * e1 + ab[1] * e2
    nn = np.cross(e1, e2); nn = nn / (np.linalg.norm(nn) + 1e-15)
    g = g - (g @ nn) * nn; gn = np.linalg.norm(g)
    if gn > 1e-8:
        return ar * (g / gn), ar
    dvec = fb - (fb @ nn) * nn; dn = np.linalg.norm(dvec)
    return (ar * (dvec / dn), ar) if dn > 1e-8 else None

def _face_directions(V, F, hf, s, fb):
    D = {}; sf = {}
    for fi in hf:
        f = F[fi]; acc = np.zeros(3); area_sum = 0.0
        svals = np.array([s[int(v)] if np.isfinite(s[int(v)]) else 0.0 for v in f])
        for k in range(1, len(f) - 1):
            p0, p1, p2 = V[int(f[0])], V[int(f[k])], V[int(f[k + 1])]
            result = _triangle_gradient(p0, p1, p2, (svals[k] - svals[0], svals[k + 1] - svals[0]), fb)
            if result is None:
                continue
            acc += result[0]; area_sum += result[1]
        D[fi] = acc / (np.linalg.norm(acc) + 1e-15) if area_sum > 0 else fb.copy()
        sf[fi] = float(np.mean(svals))
    return D, sf

def build_growth_field(V, F, face_ids, *legacy, **options):
    cfg = _uv_params.bind_legacy_options(
        normalize_growth_field_params, _GROWTH_FIELD_LEGACY_KEYS,
        legacy, options, "build_growth_field")
    """Dijkstra 根→梢距离场与逐面方向 D（3D 单位向量）。

    返回 (s, D, sf, comps, seeds)：
      s[v] 顶点测地距离（非域内顶点 inf）；D[fi] 单位方向；sf[fi] 面平均距离；
      comps 连通分量顶点列表；seeds 根种子集合。
    默认根种子口径与 v24 hair 完全一致（每连通分量 axis 最大端 top_frac，axis=1 即 top 1.5cm）。
    """
    hf = sorted(int(x) for x in face_ids)
    adj = _domain_graph(V, F, hf)
    comps = _graph_components(adj)
    seeds = _seed_vertices(V, comps, set(adj.keys()), cfg)
    s = _shortest_distances(V, adj, seeds)
    D, sf = _face_directions(V, F, hf, s, _fallback_direction(cfg["axis"], cfg["fallback_dir"]))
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

_DIR_LSCM_DEFAULTS = {
    "lam": 1.0, "g_target": 0.72, "pin_weight": 50.0,
    "target_v_scale": 0.6, "corner_nodes": None,
    "target_uv_dirs": None, "pin_uv_dir": None,
}
normalize_dir_lscm_params = _uv_params.make_param_normalizer(
    _DIR_LSCM_DEFAULTS, "solve_dir_lscm")
_DIR_LSCM_LEGACY_KEYS = (
    "lam", "g_target", "pin_weight", "target_v_scale",
    "corner_nodes", "target_uv_dirs", "pin_uv_dir",
)


class _DirLscmState:
    """一次方向 LSCM 的拓扑、三角局部标架与稀疏装配状态。"""

    def __init__(self, req, cfg):
        self.V, self.F, faces, self.D_map, self.s = req
        self.faces = sorted(int(x) for x in faces)
        self.corner_nodes = cfg["corner_nodes"]
        self.cfg = cfg
        self.rows = []; self.cols = []; self.vals = []; self.rhs = []; self.row = 0
        self._prepare_topology()
        self._prepare_triangles()

    def _prepare_topology(self):
        node_corners = {}
        node_vertex = {}
        for fi in self.faces:
            f = self.F[fi]
            if self.corner_nodes is None:
                nodes = [int(v) for v in f]
            else:
                ct = self.corner_nodes[fi]
                if len(ct) != len(f):
                    raise ValueError('corner_nodes[%d] len mismatch' % fi)
                nodes = [int(t) for t in ct]
            node_corners[fi] = nodes
            for v, nd in zip(f, nodes):
                vv = int(v)
                if nd in node_vertex and node_vertex[nd] != vv:
                    raise ValueError('UV node %d mapped to multiple 3D vertices' % nd)
                node_vertex[nd] = vv
        self.node_corners = node_corners
        self.node_vertex = node_vertex
        self.vid = sorted(node_vertex.keys())
        self.vmap = {v: i for i, v in enumerate(self.vid)}
        self.nv = len(self.vid)

    def _prepare_triangles(self):
        tris = []
        V = self.V; F = self.F; D_map = self.D_map
        vmap = self.vmap; node_corners = self.node_corners
        for fi in self.faces:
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
        self.tris = tris

    def _add_entries(self, entries, b):
        for ccoef, val in entries:
            if abs(val) > 1e-15:
                self.rows.append(self.row)
                self.cols.append(ccoef)
                self.vals.append(val)
        self.rhs.append(b)
        self.row += 1

    def _build_rows(self):
        cfg = self.cfg; lam = cfg["lam"]; g_target = cfg["g_target"]
        target_uv_dirs = cfg["target_uv_dirs"]; nv = self.nv
        last_face = self.faces[-1]
        for loc, area, dloc, ids in self.tris:
            (x0, y0), (x1, y1), (x2, y2) = loc
            gxs = [(y1 - y2) / (2 * area), (y2 - y0) / (2 * area), (y0 - y1) / (2 * area)]
            gys = [(x2 - x1) / (2 * area), (x0 - x2) / (2 * area), (x1 - x0) / (2 * area)]
            w = area ** 0.5
            ent = []
            for j in range(3):
                ent.append((ids[j], w * gxs[j]))
                ent.append((nv + ids[j], -w * gys[j]))
            self._add_entries(ent, 0.0)
            ent = []
            for j in range(3):
                ent.append((ids[j], w * gys[j]))
                ent.append((nv + ids[j], w * gxs[j]))
            self._add_entries(ent, 0.0)
            wd = (lam * area) ** 0.5
            dx, dy = dloc
            dg = [dx * gxs[j] + dy * gys[j] for j in range(3)]
            if target_uv_dirs is None:
                tx, ty = 0.0, 1.0
            else:
                tv = np.asarray(target_uv_dirs[int(last_face)], dtype=float)
                tn = float(np.linalg.norm(tv))
                tx, ty = (tv[0] / tn, tv[1] / tn) if tn > 1e-12 else (0.0, 1.0)
            ent = [(ids[j], wd * dg[j]) for j in range(3)]
            self._add_entries(ent, wd * g_target * tx)
            ent = [(nv + ids[j], wd * dg[j]) for j in range(3)]
            self._add_entries(ent, wd * g_target * ty)

    def _root_and_pin(self):
        cfg = self.cfg
        V = self.V; s = self.s; vid = self.vid; node_vertex = self.node_vertex
        verts_of_vid = np.array([node_vertex[t] for t in vid], dtype=int)
        svals = np.array([s[node_vertex[t]] for t in vid])
        svals = np.where(np.isfinite(svals), svals, V[verts_of_vid, 1] * -1 + 10)
        i_root = int(np.argmin(svals))
        i_tip = int(np.argmax(svals))
        if i_tip == i_root:
            i_tip = int(np.argmax(np.linalg.norm(V[verts_of_vid] - V[verts_of_vid[i_root]], axis=1)))
        slen = max(float(svals[i_tip] - svals[i_root]), 0.02)
        target_uv_dirs = cfg["target_uv_dirs"]; pin_uv_dir = cfg["pin_uv_dir"]
        if pin_uv_dir is None:
            if target_uv_dirs is None:
                px, py = 0.0, 1.0
            else:
                acc = np.zeros(2)
                for tv in target_uv_dirs.values():
                    tv = np.asarray(tv, dtype=float)
                    tn = float(np.linalg.norm(tv))
                    if tn > 1e-12:
                        acc += tv / tn
                pn = float(np.linalg.norm(acc))
                px, py = (acc[0] / pn, acc[1] / pn) if pn > 0.15 else (0.0, 1.0)
        else:
            pv = np.asarray(pin_uv_dir, dtype=float)
            pn = float(np.linalg.norm(pv))
            px, py = (pv[0] / pn, pv[1] / pn) if pn > 1e-12 else (0.0, 1.0)
        return i_root, i_tip, slen, px, py, svals

    def _anchor_indices(self, sparse, i_root, i_tip, svals):
        # 每个连通 UV 岛至少钉一个平移锚点：只钉全局 root/tip 时，不含它们的分裂岛
        # 只剩梯度能量，平移是零空间 → 方程奇异，稀疏求解器给的结果随平台漂移（CI 曾偶发异常/None）。
        from scipy.sparse.csgraph import connected_components
        vmap = self.vmap; node_corners = self.node_corners; nv = self.nv
        adj_r = []
        adj_c = []
        for fi in self.faces:
            nds = [vmap[t] for t in node_corners[fi]]
            for k in range(1, len(nds)):
                adj_r.extend([nds[0], nds[k]])
                adj_c.extend([nds[k], nds[0]])
        G = sparse.coo_matrix((np.ones(len(adj_r)), (adj_r, adj_c)), shape=(nv, nv)).tocsr()
        _, comp_label = connected_components(G, directed=False)
        pinned_labels = {int(comp_label[i_root]), int(comp_label[i_tip])}
        comp_nodes = {}
        for i in range(nv):
            comp_nodes.setdefault(int(comp_label[i]), []).append(i)
        anchor_idx = []
        for croot, idxs in sorted(comp_nodes.items()):
            if croot in pinned_labels:
                continue
            # 该岛 s 最小（同值取节点号最小）的节点作平移锚，固定 (u,v)=(0,0)
            anchor_idx.append(min(idxs, key=lambda i: (float(svals[i]), self.vid[i])))
        return anchor_idx

    def solve(self, sparse, spsolve):
        cfg = self.cfg; nv = self.nv; vid = self.vid
        self._build_rows()
        i_root, i_tip, slen, px, py, svals = self._root_and_pin()
        anchor_idx = self._anchor_indices(sparse, i_root, i_tip, svals)
        wpin = cfg["pin_weight"]
        self._add_entries([(i_root, wpin)], 0.0)
        self._add_entries([(nv + i_root, wpin)], 0.0)
        self._add_entries([(i_tip, wpin)], wpin * cfg["target_v_scale"] * slen * px)
        self._add_entries([(nv + i_tip, wpin)], wpin * cfg["target_v_scale"] * slen * py)
        for i_anchor in anchor_idx:
            self._add_entries([(i_anchor, wpin)], 0.0)
            self._add_entries([(nv + i_anchor, wpin)], 0.0)
        A = sparse.coo_matrix((self.vals, (self.rows, self.cols)), shape=(self.row, 2 * nv)).tocsr()
        b = np.array(self.rhs)
        H = (A.T @ A).tocsc()
        rhsvec = A.T @ b
        x = spsolve(H, rhsvec)
        if not np.all(np.isfinite(x)):
            return None
        uv = {vid[i]: np.array([x[i], x[nv + i]]) for i in range(nv)}
        return dict(uv=uv, vid=vid, vertex_of_node={t: self.node_vertex[t] for t in vid},
                    root=vid[i_root], tip=vid[i_tip], slen=slen,
                    lam=cfg["lam"], g_target=cfg["g_target"])


def solve_dir_lscm(V, F, faces, D_map, s, *legacy, **options):
    """解单 chart 的方向约束 LSCM；返回 dict(uv=节点→uv, vid, vertex_of_node, root, tip, slen, lam, g_target)。

    节点口径：
      - `corner_nodes=None`（默认）：每个 3D 顶点一个 UV 变量，对应 chart 内无内部 UV 缝（v24 头发原口径）。
      - `corner_nodes=FT`：按每面 UV 角点编号建变量，能表达 chart 内部被切开的 UV 缝（腿/袖筒等封闭柱面）。

    线性系统与 v24 A4 原实现逐项一致：
      r1 = ux - vy, r2 = uy + vx（权重 sqrt(area)）
      direction: Du=0, Dv=g_target（权重 sqrt(lam*area)）
      两针：root (u=0,v=0), tip (u=0,v=pin_weight*target_v_scale*slen)，权重 pin_weight。
      corner_nodes 切出多个互不连通的 UV 岛时，不含 root/tip 的岛各自再钉一个平移锚点
      （岛内 s 最小节点置 (0,0)），避免梯度能量对平移奇异。
      `target_uv_dirs`（默认 None）：None = Parallel 模式，目标方向恒为 +UV V；
      也可传 {face_id: (tx, ty)} 指定每面 UV 目标单位方向（如 Radial 模式的逐面径向）。
    可选配置通过 params 映射或关键字覆盖传入，旧位置参数保持兼容。
    不修改输入几何/UV；无有效三角返回 None。
    """
    from scipy import sparse
    from scipy.sparse.linalg import spsolve
    params = options.pop("params", None)
    cfg = normalize_dir_lscm_params(params, **options)
    if len(legacy) > len(_DIR_LSCM_LEGACY_KEYS):
        raise TypeError('solve_dir_lscm() takes at most %d positional config arguments' % len(_DIR_LSCM_LEGACY_KEYS))
    for key in _DIR_LSCM_LEGACY_KEYS[:len(legacy)]:
        if key in options or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("solve_dir_lscm() got multiple values for argument '%s'" % key)
    for key, value in zip(_DIR_LSCM_LEGACY_KEYS, legacy):
        cfg[key] = value
    state = _DirLscmState((V, F, faces, D_map, s), cfg)
    if not state.tris:
        return None
    return state.solve(sparse, spsolve)

def _circle_fit_center(pts):
    """Kasa 代数圆拟合；points 不足或退化返回 None。"""
    pts = np.asarray(pts, dtype=float)
    if len(pts) < 3:
        return None
    x = pts[:, 0]
    y = pts[:, 1]
    A = np.c_[2.0 * x, 2.0 * y, np.ones(len(x))]
    b = x * x + y * y
    try:
        sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    except Exception:
        return None
    if not np.all(np.isfinite(sol)):
        return None
    return np.array([sol[0], sol[1]], dtype=float)


def _boundary_loops(F, FT, faces):
    """按 UV 角点编号取 chart 边界环（每条边仅出现一次）；bow-tie 处优雅截断。"""
    edges = {}
    for fi in sorted(int(x) for x in faces):
        ft = [int(t) for t in FT[fi]]
        n = len(ft)
        for k in range(n):
            a, b = ft[k], ft[(k + 1) % n]
            key = (a, b) if a < b else (b, a)
            edges[key] = edges.get(key, 0) + 1
    bnd = [e for e, c in edges.items() if c == 1]
    adj = collections.defaultdict(list)
    for a, b in bnd:
        adj[a].append(b)
        adj[b].append(a)
    seen = set()
    loops = []
    for st in sorted(adj):
        if st in seen:
            continue
        loop = [st]
        seen.add(st)
        cur = st
        prev = None
        while True:
            nxts = [x for x in adj[cur] if x != prev and x not in seen]
            if not nxts:
                break
            prev, cur = cur, nxts[0]
            loop.append(cur)
            seen.add(cur)
        if len(loop) >= 3:
            loops.append(loop)
    return loops


def fit_uv_radial_center(VT, F, FT, faces):
    """从 UV chart 边界估计扇环形（radial）参数化中心。

    做法：沿边界环滑动窗口（窗口 = max(5, 环长//10)）做局部 Kasa 圆拟合；只收
    半径残差小的弧段窗口（直线侧边/折线被天然过滤），取窗口圆心的中位数；
    无有效窗口时退回全边界圆拟合。对同心扇环/锥台展开可恢复扇环中心。
    """
    faces = sorted(int(x) for x in faces)
    loops = _boundary_loops(F, FT, faces)
    centers = []
    for loop in loops:
        n = len(loop)
        win = max(5, n // 10)
        if n < win:
            continue
        for start in range(n):
            pts = VT[[loop[(start + k) % n] for k in range(win)]]
            c = _circle_fit_center(pts)
            if c is None or not np.all(np.isfinite(c)):
                continue
            r = np.linalg.norm(pts - c, axis=1)
            rm = float(r.mean())
            if rm <= 1e-12 or float(r.std()) > 0.08 * rm:
                continue
            centers.append(c)
    if centers:
        return np.median(np.asarray(centers, dtype=float), axis=0)
    # 回退：全部边界点圆拟合（或均值）
    bnd = sorted({x for loop in loops for x in loop})
    if len(bnd) >= 3:
        c = _circle_fit_center(VT[bnd])
        if c is not None:
            return c
        return VT[bnd].mean(0)
    pts = VT[sorted({int(t) for fi in faces for t in FT[fi]})]
    return pts.mean(0) if len(pts) else np.zeros(2)

def radial_target_dirs(VT, F, FT, faces, center=None):
    """为径向模式生成逐面 UV 目标方向 {(face_id): (tx, ty)} 与所用中心。"""
    faces = sorted(int(x) for x in faces)
    if center is None:
        center = fit_uv_radial_center(VT, F, FT, faces)
    c = np.asarray(center, dtype=float)
    dirs = {}
    for fi in faces:
        uv = VT[[int(t) for t in FT[fi]]]
        cen = uv.mean(0) - c
        n = float(np.linalg.norm(cen))
        dirs[int(fi)] = (cen[0] / n, cen[1] / n) if n > 1e-12 else (0.0, 1.0)
    return dirs, c


def evaluate_radial_alignment(V, VT, F, FT, faces, D_map, center=None):
    """按 UV 扇环径向评价 3D 方向场的对齐度（Radial 目标模式）。

    与 `uv_semantic_core.chart_metrics` 的 Parallel 口径（jd 与 +V 点积）平行：
    这里逐面取 UV 面积加权平均 jd，与面 UV 质心相对扇环中心 c 的径向单位向量点积，
    按 3D 面积加权求 dir_cons / reverse_frac。
    """
    from uv_semantic_core import face_uv_dir
    faces = sorted(int(x) for x in faces)
    if center is None:
        center = fit_uv_radial_center(VT, F, FT, faces)
    c = np.asarray(center, dtype=float)
    acc = 0.0
    rev = 0.0
    wsum = 0.0
    area3 = 0.0
    for fi in faces:
        f = F[fi]
        ft = [int(t) for t in FT[fi]]
        uv = VT[ft]
        p = [V[int(v)] for v in f]
        a3 = 0.0
        jacc = np.zeros(2)
        jw = 0.0
        for k in range(1, len(f) - 1):
            jd, ar, _ = face_uv_dir(p[0], p[k], p[k + 1], uv[0], uv[k], uv[k + 1], D_map[int(fi)])
            jacc += ar * jd
            jw += ar
            a3 += ar
        area3 += a3
        if jw <= 1e-15:
            continue
        jn = float(np.linalg.norm(jacc))
        if jn <= 1e-12:
            continue
        cen = uv.mean(0) - c
        rn = float(np.linalg.norm(cen))
        if rn <= 1e-12:
            continue
        rdir = cen / rn
        dot = float((jacc / jn) @ rdir)
        acc += a3 * dot
        rev += a3 * (dot < 0.0)
        wsum += a3
    if wsum <= 1e-15:
        return dict(faces=len(faces), area3=area3, dir_cons=0.0, reverse_frac=1.0,
                    center=[float(c[0]), float(c[1])])
    return dict(faces=len(faces), area3=float(area3),
                dir_cons=float(acc / wsum), reverse_frac=float(rev / wsum),
                center=[float(c[0]), float(c[1])])


def solve_radial_lscm(V, F, FT, faces, D_map, s, init_vt, center=None, iters=2, **kw):
    """Radial 目标模式的迭代方向 LSCM。

    从初始 UV（如原始扇环）估计/复用扇环中心，每轮按当前 UV 质心计算逐面径向目标方向
    `target_uv_dirs` 后调用 `solve_dir_lscm`；`iters=1` 即冻结初始径向目标求解一轮。
    返回最后一次求解结果并附加 `center` / `iters` / `uv`。
    """
    res = None
    c = None if center is None else np.asarray(center, dtype=float)
    cur_vt = np.array(init_vt, dtype=float, copy=True)
    for it in range(max(1, int(iters))):
        dirs, c = radial_target_dirs(cur_vt, F, FT, faces, center=c)
        res = solve_dir_lscm(V, F, faces, D_map, s, target_uv_dirs=dirs, **kw)
        if res is None:
            return None
        cur_vt = np.array(init_vt, dtype=float, copy=True)
        for nd, uv in res['uv'].items():
            cur_vt[int(nd)] = uv
    res['center'] = [float(c[0]), float(c[1])]
    res['iters'] = int(max(1, int(iters)))
    return res
