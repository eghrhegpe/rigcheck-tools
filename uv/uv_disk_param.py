# -*- coding: utf-8 -*-
"""uv_disk_param.py — 盘拓扑 UV 参数化修复（Tutte 凸边界嵌入 + SLIM 对称 Dirichlet 优化）。

来源：莲 v28 `repair_lib_v28.py`，重写为共享通用原语并补测试：
- build_disk_mesh(V,F,faces,seam_edges=None)：按面集合建立局部网格；自动按 3D 绕序统一朝向，
  沿 seam_edges 切开后要求边界恰为一个闭环（盘拓扑），否则抛 ValueError。
- tutte_positions(mesh)：边界按弧长均匀排到圆上，内部点用稀疏 Laplacian 解调和坐标（Tutte 嵌入）。
- faces_uv_from_pos(mesh,pos)：按切开后的顶点共享写出焊接 VT/FT（每 chart 一片相连盘）。
- slim_optimize(V,F,faces,seam_edges=None,maxiter=200)：固定凸边界，用 L-BFGS-B 最小化
  symmetric Dirichlet 能量 E = w * (||J||_F^2 + ||J||_F^2 / det(J)^2)，带负 det 惩罚与解析梯度。
- repair_to_uv(...)：slim_optimize 的兼容别名。
"""
import collections
import time

import numpy as np
from scipy.sparse import lil_matrix
from scipy.sparse.linalg import spsolve
from scipy.optimize import minimize

from core import uv_injectivity as inj


def _oriented_corners(F, faces, rev_set):
    ocorners = {}
    for fi in faces:
        n = len(F[fi]); ks = list(range(n))
        if fi in rev_set:
            ks = ks[::-1]
        ocorners[fi] = ks
    return ocorners


def _corner_vertices(F, faces, ocorners, seam_set):
    cid = {}; c = 0
    for fi in faces:
        for k in range(len(F[fi])):
            cid[(fi, k)] = c; c += 1
    from core.mesh_topo import union_find  # 并查集唯一实现源（不自写 find/union）
    find, union = union_find(c)
    edge_occ = collections.defaultdict(list)
    for fi in faces:
        f = [int(v) for v in F[fi]]; ks = ocorners[fi]; n = len(ks)
        for i in range(n):
            ka = ks[i]; kb = ks[(i + 1) % n]; a = f[ka]; b = f[kb]
            edge_occ[tuple(sorted((a, b)))].append((fi, ka, kb, a, b))
    for ek, lst in edge_occ.items():
        if ek in seam_set:
            continue
        if len(lst) == 2:
            (f1, k1a, k1b, a1, b1), (f2, k2a, k2b, a2, b2) = lst
            m1 = {a1: (f1, k1a), b1: (f1, k1b)}
            m2 = {a2: (f2, k2a), b2: (f2, k2b)}
            for v in m1:
                if v in m2:
                    union(cid[m1[v]], cid[m2[v]])
    roots = {}; cv = {}
    for fi in faces:
        for k in range(len(F[fi])):
            r = find(cid[(fi, k)])
            if r not in roots:
                roots[r] = len(roots)
            cv[(fi, k)] = roots[r]
    return cv, len(roots)


def _disk_tris(F, faces, ocorners, cv):
    tris = []
    for fi in faces:
        ks = ocorners[fi]
        cs = [cv[(fi, k)] for k in ks]
        for t in range(1, len(ks) - 1):
            tris.append((cs[0], cs[t], cs[t + 1], fi))
    face_cvs = [[cv[(fi, k)] for k in range(len(F[fi]))] for fi in faces]
    return tris, face_cvs


def _boundary_loop(tris):
    ec = collections.Counter()
    for a, b, c_, fi in tris:
        for u, v in ((a, b), (b, c_), (c_, a)):
            ec[(u, v)] += 1
    bnd_dir = [(u, v) for (u, v), cnt in ec.items() if cnt == 1 and (v, u) not in ec]
    if not bnd_dir:
        raise ValueError('not disk: no boundary')
    starts = collections.Counter(u for u, _v in bnd_dir)
    ends = collections.Counter(v for _u, v in bnd_dir)
    if any(cnt != 1 for cnt in starts.values()) or any(cnt != 1 for cnt in ends.values()):
        raise ValueError('not disk: boundary is not a simple manifold loop')
    nxt = {u: v for u, v in bnd_dir}
    loops = []; seen = set()
    for st in sorted(nxt):
        if st in seen:
            continue
        loop = []; cur = st
        while cur not in seen:
            seen.add(cur); loop.append(cur)
            if cur not in nxt:
                raise ValueError('not disk: open boundary chain')
            cur = nxt[cur]
        if cur != st:
            raise ValueError('not disk: boundary chain does not close')
        loops.append(loop)
    if len(loops) != 1:
        raise ValueError('not disk: boundary loops=%d' % len(loops))
    return loops[0], ec


def _disk_vertex_positions(V, F, faces, cv, nv):
    v3 = np.zeros((nv, 3)); got = np.zeros(nv, bool)
    V = np.asarray(V, float)
    for fi in faces:
        for k in range(len(F[fi])):
            ci_ = cv[(fi, k)]
            if not got[ci_]:
                v3[ci_] = V[int(F[fi][k])]; got[ci_] = True
    return v3


def build_disk_mesh(V, F, faces, seam_edges=None):
    """从面集合构造盘拓扑局部网格（不依赖 VT/UV）。返回 dict(faces,nv,tris,ec,boundary,v3,face_cvs,rev)。"""
    faces = sorted(int(x) for x in faces)
    if not faces:
        raise ValueError('build_disk_mesh: empty faces')
    seam_set = {tuple(sorted(int(x) for x in e)) for e in (seam_edges or [])}
    _par, _bad, _nonman, rev, _comps = inj.face_orientation_parity(F, faces)
    rev_set = set(int(x) for x in rev)
    ocorners = _oriented_corners(F, faces, rev_set)
    cv, nv = _corner_vertices(F, faces, ocorners, seam_set)
    tris, face_cvs = _disk_tris(F, faces, ocorners, cv)
    loop, ec = _boundary_loop(tris)
    v3 = _disk_vertex_positions(V, F, faces, cv, nv)
    return dict(faces=faces, nv=nv, tris=tris, ec=ec, boundary=loop, v3=v3,
                face_cvs=face_cvs, rev=rev_set)


def tutte_positions(mesh):
    """Tutte 嵌入：边界按边长弧长均匀放到圆上，内部点解调和坐标；返回 (pos(nv,2), interior_ids)。"""
    nv = mesh['nv']; loop = list(mesh['boundary']); v3 = mesh['v3']; tris = mesh['tris']
    if len(loop) < 3:
        raise ValueError('disk boundary needs at least 3 vertices')
    per = np.zeros(len(loop))
    for i in range(len(loop)):
        a = loop[i]; b = loop[(i + 1) % len(loop)]
        per[i] = float(np.linalg.norm(v3[b] - v3[a]))
    P = float(per.sum()); cum = np.concatenate([[0.0], np.cumsum(per)])
    if P < 1e-12:
        ang = 2 * np.pi * np.arange(len(loop)) / float(len(loop)); R = 1.0
    else:
        ang = 2 * np.pi * cum[:-1] / P; R = P / (2 * np.pi)
    pos = np.zeros((nv, 2))
    for i, v in enumerate(loop):
        pos[v] = [R * np.cos(ang[i]), R * np.sin(ang[i])]
    isb = np.zeros(nv, bool); isb[loop] = True
    inter = np.where(~isb)[0]; idx = {v: i for i, v in enumerate(inter)}
    nbr = collections.defaultdict(set)
    for (a, b, c_, fi) in tris:
        nbr[a].update([b, c_]); nbr[b].update([a, c_]); nbr[c_].update([a, b])
    N = len(inter)
    if N > 0:
        A = lil_matrix((N, N)); bx = np.zeros(N); by = np.zeros(N)
        for v in inter:
            i = idx[v]; nb = list(nbr[v])
            if not nb:
                raise ValueError('not disk: isolated interior vertex %d' % int(v))
            A[i, i] = len(nb)
            for u in nb:
                if isb[u]:
                    bx[i] += pos[u, 0]; by[i] += pos[u, 1]
                else:
                    A[i, idx[u]] -= 1.0
        x = spsolve(A.tocsr(), bx); y = spsolve(A.tocsr(), by)
        if not (np.all(np.isfinite(x)) and np.all(np.isfinite(y))):
            raise ValueError('Tutte solve produced non-finite coordinates')
        for v in inter:
            pos[v] = [x[idx[v]], y[idx[v]]]
    return pos, inter


def faces_uv_from_pos(mesh, pos):
    """把切顶点坐标转成焊接的 VT/FT（FT 行按 mesh['faces'] 顺序，对应原 F 的角点顺序）。"""
    pos = np.asarray(pos, float)
    VT = pos.reshape(-1, 2).copy()
    FT = [[int(v) for v in row] for row in mesh['face_cvs']]
    return VT, FT


_SlimLayout = collections.namedtuple("_SlimLayout", "tri invP w nv free")


def _slim_frame(mesh):
    nv = mesh['nv']; tris = mesh['tris']; v3 = mesh['v3']
    tri_arr = np.array([[a, b, c_] for a, b, c_, _fi in tris], dtype=int)
    p0 = v3[tri_arr[:, 0]]; p1 = v3[tri_arr[:, 1]]; p2 = v3[tri_arr[:, 2]]
    e1 = p1 - p0; e2 = p2 - p0
    n = np.cross(e1, e2); norm = np.linalg.norm(n, axis=1)
    good = norm > 1e-12
    if not np.any(good):
        raise ValueError('slim_optimize: all triangles are 3D-degenerate')
    tri = tri_arr[good]
    eg1 = e1[good]; eg2 = e2[good]; ng = n[good]; normg = norm[good]
    l1 = np.linalg.norm(eg1, axis=1); l1 = np.maximum(l1, 1e-12)
    bx = eg1 / l1[:, None]
    nhat = ng / normg[:, None]
    by = np.cross(nhat, bx)
    r2x = np.einsum('ij,ij->i', eg2, bx)
    r2y = np.einsum('ij,ij->i', eg2, by)
    Pmat = np.zeros((len(tri), 2, 2), float)
    Pmat[:, 0, 0] = l1; Pmat[:, 0, 1] = r2x; Pmat[:, 1, 1] = r2y
    detP = l1 * r2y
    badp = np.abs(detP) < 1e-15
    if np.any(badp):
        detP = np.where(badp, 1e-15, detP)
    invP = np.zeros_like(Pmat)
    invP[:, 0, 0] = 1.0 / l1
    invP[:, 0, 1] = -r2x / detP
    invP[:, 1, 1] = 1.0 / r2y
    areas = 0.5 * normg
    w = areas / max(float(np.mean(areas)), 1e-12)
    boundary_set = set(int(x) for x in mesh['boundary'])
    free = np.array([i for i in range(nv) if i not in boundary_set], dtype=int)
    return _SlimLayout(tri, invP, w, nv, free)


def _pack_functions(pos, layout: _SlimLayout):
    free = layout.free

    def unpack(x):
        p = pos.copy()
        if len(free):
            p[free, 0] = x[0::2]; p[free, 1] = x[1::2]
        return p

    def pack(p):
        x = np.zeros(2 * len(free))
        if len(free):
            x[0::2] = p[free, 0]; x[1::2] = p[free, 1]
        return x
    return unpack, pack


def _slim_objective(layout: _SlimLayout, unpack):
    tri, invP, w, nv, free = layout
    eps = 1e-8

    def fun(x):
        p = unpack(x)
        U = np.empty((len(tri), 2, 2), float)
        U[:, 0, 0] = p[tri[:, 1], 0] - p[tri[:, 0], 0]
        U[:, 1, 0] = p[tri[:, 1], 1] - p[tri[:, 0], 1]
        U[:, 0, 1] = p[tri[:, 2], 0] - p[tri[:, 0], 0]
        U[:, 1, 1] = p[tri[:, 2], 1] - p[tri[:, 0], 1]
        J = np.einsum('tij,tjk->tik', U, invP)
        a = J[:, 0, 0]; b = J[:, 0, 1]; c = J[:, 1, 0]; d = J[:, 1, 1]
        D = a * d - b * c
        F2 = a * a + b * b + c * c + d * d
        neg = D < eps
        Dc = np.where(neg, eps, D)
        invD2 = 1.0 / (Dc * Dc); invD3 = invD2 / Dc
        E = float(np.sum(w * (F2 + F2 * invD2)))
        C = np.empty_like(J)
        C[:, 0, 0] = d; C[:, 0, 1] = -c; C[:, 1, 0] = -b; C[:, 1, 1] = a
        g = 2.0 * w[:, None, None] * (J * (1.0 + invD2)[:, None, None]
                                      - (F2 * invD3)[:, None, None] * C)
        if np.any(neg):
            gap = np.maximum(eps - D, 0.0)
            E += float(np.sum(1e3 * w * gap * gap))
            g = g + (-2.0 * 1e3 * w * gap)[:, None, None] * C
        gU = np.einsum('tij,tkj->tik', g, invP)
        G = np.zeros((nv, 2))
        gb = gU[:, :, 0]; gc = gU[:, :, 1]
        np.add.at(G, tri[:, 1], gb)
        np.add.at(G, tri[:, 2], gc)
        np.add.at(G, tri[:, 0], -(gb + gc))
        grad = np.zeros(2 * len(free))
        if len(free):
            grad[0::2] = G[free, 0]; grad[1::2] = G[free, 1]
        return E, grad
    return fun


def _optimize_slim(fun, x0, maxiter, verbose, energy_before):
    res = None
    x_final = x0
    if len(x0) > 0 and int(maxiter) > 0:
        res = minimize(fun, x0, jac=True, method='L-BFGS-B',
                       options=dict(maxiter=int(maxiter), maxfun=int(maxiter) * 3,
                                    ftol=1e-12, gtol=1e-7, maxls=30))
        x_final = np.asarray(res.x, float)
        if verbose:
            print('slim_optimize: energy %.6g -> %.6g, nit=%d success=%s'
                  % (energy_before, float(res.fun), int(res.nit), bool(res.success)), flush=True)
    return res, x_final


def slim_optimize(V, F, faces, seam_edges=None, maxiter=200, **params):
    """固定 Tutte 凸边界，最小化 symmetric Dirichlet 能量；返回 dict(VT,FT,pos,mesh,res,fun,pack,unpack,x0,energy_before,energy_after,elapsed_s)。"""
    verbose = bool(params.pop('verbose', False))
    if params:
        raise TypeError('unexpected slim_optimize keyword(s): %s' % ', '.join(sorted(params)))
    t0 = time.time()
    mesh = build_disk_mesh(V, F, faces, seam_edges)
    pos, _inter = tutte_positions(mesh)
    layout = _slim_frame(mesh)
    unpack, pack = _pack_functions(pos, layout)
    fun = _slim_objective(layout, unpack)
    x0 = pack(pos)
    energy_before = fun(x0)[0]
    res, x_final = _optimize_slim(fun, x0, maxiter, verbose, energy_before)
    pos_final = unpack(x_final)
    energy_after = fun(pack(pos_final))[0]
    VT, FT = faces_uv_from_pos(mesh, pos_final)
    return dict(VT=VT, FT=FT, pos=pos_final, mesh=mesh, res=res, fun=fun, pack=pack, unpack=unpack,
                x0=x0, energy_before=energy_before, energy_after=energy_after,
                elapsed_s=round(time.time() - t0, 3))


def repair_to_uv(V, F, faces, seam_edges=None, maxiter=200, **params):
    """兼容别名：盘参数化修复入口，等价于 slim_optimize。"""
    return slim_optimize(V, F, faces, seam_edges=seam_edges, maxiter=maxiter, **params)