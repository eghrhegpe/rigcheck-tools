# -*- coding: utf-8 -*-
"""UV chart 切分与拼接：合法子 chart 划分、空间二分、V/VT 展开、拆缝、共享 VT 拆分与整岛回正。

从 core.uv_legalize 拆出；公共入口由 core.uv_legalize 门面重导出。"""
import collections
import numpy as np

from core import uv_injectivity as inj


exact_legal = inj.exact_legal


def _chart_signed_uv_area(VT, F, FT, faces):
    sa = 0.0
    for fi in faces:
        f = [int(x) for x in F[int(fi)]]
        ft = [int(x) for x in FT[int(fi)]]
        uv = VT[ft]
        for k in range(1, len(f) - 1):
            sa += ((uv[k, 0] - uv[0, 0]) * (uv[k + 1, 1] - uv[0, 1])
                   - (uv[k, 1] - uv[0, 1]) * (uv[k + 1, 0] - uv[0, 0]))
    return 0.5 * sa


def mirror_chart_uv(VT, F, FT, faces, axis=0):
    """在 chart 自身 bbox 内反射 U 或 V（不移动 bbox，不改面积/周长）。返回新 VT（不修改输入）。"""
    VT2 = np.array(VT, float, copy=True)
    tids = sorted({int(t) for fi in faces for t in FT[int(fi)]})
    if not tids:
        return VT2
    pts = VT2[tids]
    lo, hi = float(pts[:, axis].min()), float(pts[:, axis].max())
    VT2[tids, axis] = lo + hi - VT2[tids, axis]
    return VT2


def partition_chart_legal(V, VT, F, FT, faces, zero_tol=1e-12, area_tol=1e-12, eps=1e-12):
    """把单个非法 chart 的面拆成若干精确合法子 chart（返回面列表的列表）。

    只沿共享 3D 边（优先，长边先）或共享 3D 顶点邻接合并；候选联合体必须通过
    uv_injectivity.audit_faces 全项（canonical/raw/deg/overlap/mirror）。每个面单独起组，
    因而单面若本身合法（无非零 UV 退化/负面积）一定可保留。degenerate 单面不应传进来。
    """
    faces = [int(x) for x in faces]
    if len(faces) <= 1:
        return [faces]
    edge_map = collections.defaultdict(list)
    vert_map = collections.defaultdict(list)
    for fi in faces:
        f = [int(v) for v in F[fi]]
        for v in set(f):
            vert_map[v].append(fi)
        for k in range(len(f)):
            a, b = f[k], f[(k + 1) % len(f)]
            edge_map[(a, b) if a < b else (b, a)].append(fi)
    pairs = {}
    for e, fs in edge_map.items():
        if len(fs) == 2:
            fa, fb = fs
            L = float(np.linalg.norm(V[e[0]] - V[e[1]])) if V is not None else 0.0
            pairs[(min(fa, fb), max(fa, fb))] = L + 1e6
    for v, fs in vert_map.items():
        for i in range(len(fs)):
            for j in range(i + 1, len(fs)):
                key = (min(fs[i], fs[j]), max(fs[i], fs[j]))
                if key not in pairs:
                    pairs[key] = 1.0
    order = sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0]))
    from core.mesh_topo import lazy_union_find  # 统一并查集实现源
    find, union, _count = lazy_union_find()
    members = {}
    for fi in faces:
        find(fi); members[fi] = [fi]
    for (fa, fb), _w in order:
        ra, rb = find(fa), find(fb)
        if ra == rb:
            continue
        cand = members[ra] + members[rb]
        r = inj.audit_faces(V, VT, F, FT, cand, zero_tol=zero_tol, area_tol=area_tol, eps=eps, include_pairs=False)
        if exact_legal(r):
            merged = members.pop(ra) + members.pop(rb)
            union(ra, rb)
            members[find(ra)] = merged
    return sorted([sorted(v) for v in members.values()])


def partition_chart_spatial(V, VT, F, FT, faces, zero_tol=1e-12, area_tol=1e-12,
                            eps=1e-12, min_faces=1):
    """按 3D 面心 PCA 主轴中位递归二分非法 chart，直到每片通过精确审计；返回 (pieces, stats)。

    比 partition_chart_legal 的贪心并查集合并更适合 1000+ 面大 chart 的快速拆片；单面仍非法时
    原样返回（由 repair_illegal_charts 做单面正面积修复）。pieces 为面列表的列表，覆盖输入 faces 且不重。
    """
    V = np.asarray(V, float)
    F = np.asarray(F, dtype=object)
    stats = dict(nodes=0, audits=0, max_depth=0)

    def audit(fs):
        stats['audits'] += 1
        return inj.audit_faces(V, VT, F, FT, fs, zero_tol=zero_tol, area_tol=area_tol,
                               eps=eps, include_pairs=False)

    def rec(fs, depth=0):
        stats['nodes'] += 1
        stats['max_depth'] = max(stats['max_depth'], depth)
        fs = [int(x) for x in fs]
        r = audit(fs)
        if exact_legal(r):
            return [fs]
        if len(fs) <= 1 or len(fs) <= int(min_faces):
            return [fs]
        cen = np.asarray([V[[int(x) for x in F[fi]]].mean(0) for fi in fs], float)
        X = cen - cen.mean(0)
        try:
            _w, vec = np.linalg.eigh(X.T @ X)
            proj = X @ vec[:, -1]
        except Exception:
            proj = np.arange(len(fs), dtype=float)
        span = float(proj.max() - proj.min())
        if span < 1e-12:
            order = np.argsort(np.asarray(fs), kind='stable')
        else:
            order = np.argsort(proj, kind='stable')
        half = len(fs) // 2
        A = [fs[i] for i in order[:half]]
        B = [fs[i] for i in order[half:]]
        if not A or not B:
            order = np.argsort(np.asarray(fs), kind='stable')
            half = len(fs) // 2
            A = [fs[i] for i in order[:half]]
            B = [fs[i] for i in order[half:]]
        if not A or not B:
            return [fs]
        return rec(A, depth + 1) + rec(B, depth + 1)

    pieces = rec(list(faces), 0)
    return pieces, stats


def align_vertices_by_vt(V, VT, F, FT):
    """按 (3D 顶点, VT id) 展开为 V/VT 等长网格（xatlas add_mesh(uvs=) 输入约束）。

    返回 (V2, VT2, F2, FT2)，其中 len(V2)==len(VT2)，每个面的 (F2[fi][k], FT2[fi][k]) 索引一一对应；
    只复制角点、不改 3D 坐标或 UV 值。
    """
    V = np.asarray(V, float)
    VT = np.asarray(VT, float)
    F = np.asarray(F, dtype=object)
    FT = np.asarray(FT, dtype=object)
    V2 = []; VT2 = []; F2 = []; FT2 = []
    mp = {}
    for fi in range(len(F)):
        row = []
        for v, t in zip(F[fi], FT[fi]):
            key = (int(v), int(t))
            if key not in mp:
                mp[key] = len(V2)
                V2.append(V[int(v)].copy())
                VT2.append(VT[int(t)].copy())
            row.append(mp[key])
        F2.append(row)
        FT2.append(list(row))
    return (np.asarray(V2, float), np.asarray(VT2, float),
            np.array(F2, dtype=object), np.array(FT2, dtype=object))


def split_charts_to_seams(V, VT, F, FT, chart_faces):
    """按 chart 复制 V/VT 缝点，返回 (Vn,VTn,Fn,FTn,face_chart_id)。用于让 packer 识别独立岛。"""
    Vn, VTn = [], []
    Fn = [None] * len(F)
    FTn = [None] * len(FT)
    fcid = [None] * len(F)
    for cid, faces in enumerate(chart_faces):
        mpv, mpt = {}, {}
        for fi in faces:
            rv, rt = [], []
            for v, t in zip(F[int(fi)], FT[int(fi)]):
                kv, kt = int(v), int(t)
                if kv not in mpv:
                    mpv[kv] = len(Vn); Vn.append(np.asarray(V[kv], float).copy())
                if kt not in mpt:
                    mpt[kt] = len(VTn); VTn.append(np.asarray(VT[kt], float).copy())
                rv.append(mpv[kv]); rt.append(mpt[kt])
            Fn[int(fi)] = rv; FTn[int(fi)] = rt; fcid[int(fi)] = cid
    if any(x is None for x in Fn) or any(x is None for x in FTn):
        raise ValueError('chart_faces 未覆盖全部面')
    return (np.asarray(Vn, float), np.asarray(VTn, float),
            np.array(Fn, dtype=object), np.array(FTn, dtype=object), fcid)


def split_shared_uv_indices(VT, FT, chart_faces):
    """只拆分跨 chart 共用的 VT 索引，返回新 (VT, FT)，不复制 3D 顶点。

    chart_faces 是要隔离的、不重叠的面集合；未选面保留原索引。
    原索引留给未选面或首个引用它的分组，后续分组按原 VT 索引顺序追加拷贝。
    """
    groups = [tuple(map(int, faces)) for faces in chart_faces]
    selected = [fi for faces in groups for fi in faces]
    if any(fi < 0 or fi >= len(FT) for fi in selected) or len(set(selected)) != len(selected):
        raise ValueError('chart_faces must contain disjoint valid face indices')
    uv = np.asarray(VT)
    corners = [list(row) for row in FT]
    ids_by_chart, used = _chart_uv_references(FT, groups)
    clones = []
    for faces, ids in zip(groups, ids_by_chart):
        if ids and (ids[0] < 0 or ids[-1] >= len(uv)):
            raise ValueError('selected face has an invalid UV index')
        remap = {}
        for t in ids:
            if t in used:
                remap[t] = len(uv) + len(clones)
                clones.append(t)
            used.add(t)
        if remap:
            for fi in faces:
                corners[fi] = [remap.get(t, t) for t in corners[fi]]
    return np.concatenate((uv, uv[clones])), np.array(corners, dtype=object)


def canonicalize_whole_negative_charts(V, VT, F, FT, groups=None):
    """在 bbox 内镜像回正独占 UV 索引的负向 chart；返回 (VT2, mirrored_chart_ids)。"""
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    _, movable = _chart_uv_ownership(FT, groups)
    mirrored = []
    for ci, faces in enumerate(groups):
        if movable[ci] and _chart_signed_uv_area(VT2, F, FT, faces) < 0.0:
            VT2 = mirror_chart_uv(VT2, F, FT, faces, axis=0)
            mirrored.append(ci)
    return VT2, mirrored


def _chart_uv_ids(FT, faces):
    return sorted({int(t) for fi in faces for t in FT[int(fi)]})


def _chart_uv_references(FT, groups):
    ids_by_chart = [_chart_uv_ids(FT, faces) for faces in groups]
    covered = {int(fi) for faces in groups for fi in faces}
    outside = {int(t) for fi, row in enumerate(FT) if fi not in covered for t in row}
    return ids_by_chart, outside


def _chart_uv_ownership(FT, groups):
    ids_by_chart, outside = _chart_uv_references(FT, groups)
    owners = collections.Counter(t for ids in ids_by_chart for t in ids)
    movable = [all(t >= 0 and owners[t] == 1 and t not in outside for t in ids)
               for ids in ids_by_chart]
    return ids_by_chart, movable
