# -*- coding: utf-8 -*-
"""uv_legalize.py — 可跨资产复用的 UV 生成/合法化原语（精确审计驱动，不绑主线资产）。

流程（零 UV 白模先在 S4a 产出候选图集后使用）：
  partition_chart_legal  : 对精确审计不通过的 chart，按 UV/3D 邻接贪心合并面，只在联合体精确合法时合并；
                           把非法 chart 拆成若干合法子 chart（保留原 UV 坐标，不改形状）。
  split_charts_to_seams  : 按子 chart 复制 V/VT 缝点，写出可直接进 xatlas/Blender 重排料的三角网格。
  xatlas_pack_existing   : 用 xatlas 原生 packer 重排已有 UV（add_mesh + use_input_mesh_uvs），不重展。
  canonicalize_whole_negative_charts : xatlas 会镜像部分 chart，按 bbox 反射回正朝向（面积/形状不变）。
  resolve_cross_uv_overlaps : 对残余跨 chart 微小重叠，收缩较小 chart 直到与邻岛无正面积相交。
  fill_zero_uv_faces     : 把超小/零 UV 面（xatlas 可能丢弃）作为微三角放进预留条带，保证面数不丢。
  whole_atlas_audit      : 逐 chart 精确审计聚合 + 全图精确重叠（跨 chart 也计入）。
所有判定复用 uv_injectivity；精确 2D 重叠是最终合法性判据，栅格仅诊断。
"""
import collections
import numpy as np

from uv import uv_injectivity as inj


def exact_legal(r):
    """严格合法：canonical/raw 翻面=0、UV 退化=0、正面积重叠=0、整岛镜像=False。"""
    return (int(r.get('canonical_flipped_faces', 0)) == 0
            and int(r.get('flipped_faces', 0)) == 0
            and int(r.get('degenerate_triangles', 0)) == 0
            and int(r.get('overlap_pairs', 0)) == 0
            and not bool(r.get('canonical_whole_island_mirrored', False))
            and not bool(r.get('whole_island_mirrored', False)))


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
    from mesh.mesh_topo import lazy_union_find  # 统一并查集实现源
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


def canonicalize_whole_negative_charts(V, VT, F, FT, groups=None):
    """把总 signed UV 面积为负的整 chart 在其 bbox 内镜像回正；返回 (VT2, mirrored_chart_ids)。"""
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    mirrored = []
    for ci, faces in enumerate(groups):
        if _chart_signed_uv_area(VT2, F, FT, faces) < 0.0:
            VT2 = mirror_chart_uv(VT2, F, FT, faces, axis=0)
            mirrored.append(ci)
    return VT2, mirrored


def _tri_records(VT, F, FT, groups):
    tris = []
    for ci, faces in enumerate(groups):
        for fi in faces:
            fi = int(fi)
            f = [int(x) for x in F[fi]]; ft = [int(x) for x in FT[fi]]
            for k in range(1, len(f) - 1):
                pts = np.array([VT[ft[0]], VT[ft[k]], VT[ft[k + 1]]], float)
                if abs((pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1])
                       - (pts[1, 1] - pts[0, 1]) * (pts[2, 0] - pts[0, 0])) > 2e-12:
                    tris.append(dict(face=fi, gi=ci, pts=pts))
    return tris


def find_cross_chart_overlaps(VT, F, FT, groups=None, area_tol=1e-12, eps=1e-12, max_pairs=200000):
    """全图精确重叠中只保留跨 chart 对；返回 list[(chart_a,chart_b,area)]。"""
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    tris = _tri_records(VT, F, FT, groups)
    pairs, _area, _by = inj.find_overlaps(tris, area_tol=area_tol, eps=eps, max_pairs=max_pairs)
    out = []
    for a, b, ar in pairs:
        ga, gb = tris[a]['gi'], tris[b]['gi']
        if ga != gb:
            out.append((ga, gb, float(ar)))
    return out


def _chart_tris(VT, F, FT, faces):
    out = []
    for fi in faces:
        fi = int(fi); f = [int(x) for x in F[fi]]; ft = [int(x) for x in FT[fi]]
        for k in range(1, len(f) - 1):
            pts = np.array([VT[ft[0]], VT[ft[k]], VT[ft[k + 1]]], float)
            if abs((pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1])
                   - (pts[1, 1] - pts[0, 1]) * (pts[2, 0] - pts[0, 0])) > 2e-12:
                out.append(pts)
    return out


def _pair_overlap(ta, tb, area_tol=1e-12, eps=1e-12):
    n = 0; s = 0.0
    for a in ta:
        amin, amax = a.min(0), a.max(0)
        for b in tb:
            if (b[:, 0].max() < amin[0] - eps or b[:, 0].min() > amax[0] + eps
                    or b[:, 1].max() < amin[1] - eps or b[:, 1].min() > amax[1] + eps):
                continue
            ok, ar = inj.tri_positive_overlap(a, b, area_tol=area_tol, eps=eps)
            if ok:
                n += 1; s += ar
    return n, s


def _scale_chart(VT, faces, F, FT, factor):
    tids = sorted({int(t) for fi in faces for t in FT[int(fi)]})
    if not tids:
        return
    p = VT[tids]; cen = p.mean(0)
    VT[tids] = (p - cen) * factor + cen


def resolve_cross_uv_overlaps(V, VT, F, FT, groups=None, max_iters=12,
                              factors=(0.999, 0.995, 0.99, 0.98, 0.96, 0.94, 0.92, 0.9, 0.85, 0.8, 0.7, 0.5)):
    """收缩较小 chart 消解跨 chart 微小重叠；返回 (VT2, fixes)。最终仍以 whole_atlas_audit 复核。"""
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    fixes = []
    for it in range(max_iters):
        cross = find_cross_chart_overlaps(VT2, F, FT, groups)
        if not cross:
            break
        pairs = sorted(cross, key=lambda x: -x[2])
        seen = set(); cache = {}

        def get_tris(ci):
            if ci not in cache:
                cache[ci] = _chart_tris(VT2, F, FT, groups[ci])
            return cache[ci]

        for ga, gb, ar in pairs:
            if ga in seen or gb in seen:
                continue
            tgt = ga if len(groups[ga]) <= len(groups[gb]) else gb
            oth = gb if tgt == ga else ga
            ok = False
            for sc in factors:
                VTt = VT2.copy(); _scale_chart(VTt, groups[tgt], F, FT, sc)
                n, _s = _pair_overlap(_chart_tris(VTt, F, FT, groups[tgt]), get_tris(oth))
                if n == 0:
                    VT2 = VTt; cache[oth] = _chart_tris(VT2, F, FT, groups[oth])
                    seen.add(tgt); fixes.append(dict(step=it, target=tgt, factor=float(sc), pair=(ga, gb), area=float(ar)))
                    ok = True; break
            if not ok:
                _scale_chart(VT2, groups[ga], F, FT, 0.95)
                _scale_chart(VT2, groups[gb], F, FT, 0.95)
                fixes.append(dict(step=it, target='both', factor=0.95, pair=(ga, gb), area=float(ar)))
                cache.clear()
    return VT2, fixes


def find_zero_uv_faces(VT, F, FT, zero_tol=1e-12):
    """返回 UV 面积<=zero_tol（含 xatlas 丢弃后全 0）的面 id 列表。"""
    out = []
    for fi in range(len(F)):
        ft = [int(t) for t in FT[fi]]
        if not ft or max(ft) >= len(VT):
            out.append(fi); continue
        uv = VT[ft]; s = 0.0
        for k in range(1, len(uv) - 1):
            s += 0.5 * abs((uv[k, 0] - uv[0, 0]) * (uv[k + 1, 1] - uv[0, 1])
                           - (uv[k, 1] - uv[0, 1]) * (uv[k + 1, 0] - uv[0, 0]))
        if s <= zero_tol:
            out.append(fi)
    return out


def fill_zero_uv_faces(VT, F, FT, faces, reserve_w=0.014, pad=0.0008, tri_half=0.0009, tri_h=0.0018, y_margin=0.02):
    """把丢弃/零 UV 面放进右侧预留条带的独立微三角，返回 (VT2, FT2, meta)。

    仅支持三角面（调用方应已完成三角化）。先将原图整体等比缩到 1-reserve_w，条带
    x∈[1-reserve_w+pad, 1-pad] 内按 4 列网格摆微三角；每个面独享 3 个新 vt，微三角按面角顺序
    保持 raw UV 正面积（单个微 chart 因此 canonical/raw 合法）。
    """
    faces = [int(x) for x in faces]
    if not faces:
        return np.array(VT, float, copy=True), [list(x) for x in FT], dict(filled=0, strip=None)
    non_tri = [fi for fi in faces if len(F[int(fi)]) != 3]
    if non_tri:
        raise ValueError('fill_zero_uv_faces 仅支持三角面，收到非三角面: %r' % non_tri[:5])
    VT2 = np.array(VT, float, copy=True) * (1.0 - reserve_w)
    FT2 = [list(map(int, row)) for row in FT]
    cols = 4
    rows = (len(faces) + cols - 1) // cols
    x0 = 1.0 - reserve_w + pad; x1 = 1.0 - pad
    cellw = (x1 - x0) / cols
    cellh = max(float(tri_h * 2.5), (1.0 - 2 * y_margin) / max(rows, 1))
    used = 0
    for k, fi in enumerate(faces):
        col = k % cols; row = k // cols
        cx = x0 + (col + 0.5) * cellw
        cy = y_margin + (row + 0.5) * cellh
        half = min(tri_half, cellw * 0.35); h = min(tri_h, cellh * 0.6)
        p = np.array([[cx - half, cy - h * 0.5], [cx + half, cy - h * 0.5], [cx, cy + h * 0.5]], float)
        a2 = ((p[1, 0] - p[0, 0]) * (p[2, 1] - p[0, 1])
              - (p[1, 1] - p[0, 1]) * (p[2, 0] - p[0, 0]))
        if a2 < 0:
            p[[1, 2]] = p[[2, 1]]
        start = len(VT2)
        VT2 = np.vstack([VT2, p])
        FT2[fi] = [start, start + 1, start + 2]
        used += 1
    return VT2, FT2, dict(filled=used, strip=[x0, 1.0 - pad, y_margin, 1.0 - y_margin],
                          scale=1.0 - reserve_w, cols=cols, rows=rows)


def xatlas_pack_existing(V, VT, F, FT, padding=2, resolution=2048, brute_force=True,
                         rotate_charts=False, rotate_charts_to_axis=False):
    """用 xatlas 原生 packer 重排已有 UV（必须已是三角面、V/VT 按 chart 拆缝）。返回 packed dict。"""
    import xatlas  # 延迟导入：纯算法测试环境可不装 xatlas
    tris = np.array([[int(v) for v in f] for f in F], dtype=np.uint32)
    if tris.ndim != 2 or tris.shape[1] != 3:
        raise ValueError('xatlas_pack_existing 需要全三角面网格')
    uvs = np.asarray(VT, dtype=np.float32)
    atlas = xatlas.Atlas()
    atlas.add_mesh(np.asarray(V, dtype=np.float32), tris, uvs=uvs)
    co = xatlas.ChartOptions(); co.use_input_mesh_uvs = True
    po = xatlas.PackOptions(); po.bruteForce = bool(brute_force)
    po.rotate_charts = bool(rotate_charts); po.rotate_charts_to_axis = bool(rotate_charts_to_axis)
    po.padding = int(padding); po.resolution = int(resolution)
    atlas.generate(chart_options=co, pack_options=po)
    vm, idx, uv = atlas.get_mesh(0)
    Vp = np.asarray(V, float)[vm]
    Fp = np.array([[int(x) for x in row] for row in idx], dtype=object)
    return dict(V=Vp, VT=np.asarray(uv, float), F=Fp, FT=np.array([list(r) for r in Fp], dtype=object),
                meta=dict(utilization=float(atlas.utilization), xatlas_charts=int(atlas.chart_count)))


def whole_atlas_audit(V, VT, F, FT, zero_tol=1e-12, area_tol=1e-12, eps=1e-12,
                      include_pairs=True, max_pairs=200000):
    """逐 chart 精确合法性聚合 + 全图精确重叠（跨 chart 也计入）。"""
    groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    agg = collections.Counter(); bad = []
    for ci, faces in enumerate(groups):
        r = inj.audit_faces(V, VT, F, FT, faces, zero_tol=zero_tol, area_tol=area_tol, eps=eps,
                            include_pairs=include_pairs)
        for k in ('canonical_flipped_faces', 'flipped_faces', 'degenerate_triangles',
                  'overlap_pairs', 'canonical_whole_island_mirrored'):
            agg[k] += int(r[k])
        if not exact_legal(r):
            bad.append(ci)
    tris = _tri_records(VT, F, FT, groups)
    pairs, parea, _by = inj.find_overlaps(tris, area_tol=area_tol, eps=eps, max_pairs=max_pairs)
    cross = sum(1 for a, b, _ar in pairs if tris[a]['gi'] != tris[b]['gi'])
    return dict(charts=len(groups), faces=len(F), triangles=len(tris), within=dict(agg),
                bad_charts=len(bad), whole_pairs=len(pairs), cross_chart_pairs=cross,
                whole_area=float(parea), audit_legal=(len(bad) == 0 and len(pairs) == 0))
