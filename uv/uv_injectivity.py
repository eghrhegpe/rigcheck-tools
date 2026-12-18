# -*- coding: utf-8 -*-
"""uv_injectivity.py — UV 映射合法性原语：严格翻转/退化检测 + 精确正面积三角形重叠 + 合法候选回退。

口径（与历史/正式闸门对齐）：
- 局部单射：按面扇区三角化（quad/ngon 与 uv_semantic_core.flip_stats 一致），任一三角有向 UV 面积
  `cr < -zero_tol` 记该面翻面；`|cr| <= zero_tol` 记退化（单独计数，不冒充翻面）。
- 全局单射：同一 chart/面集合内任意两个不同三角扇区，若三角形正面积相交（严格 > area_tol；
  共边/共点/共线段等零面积接触不算）即记重叠。相邻三角折返产生正面积同样计入。
- 精确相交：SAT 宽相分离（eps=1e-12，可参数化）+ Sutherland-Hodgman 裁剪面积（复用 uv_overlap.clip_area）。
- 空间加速：sweep-line（按 minx 排序 + 活跃集 y-range 过滤），避免 O(n²)；栅格/视觉统计仅作诊断。
- 合法候选回退：只在 legal=True 的候选中按偏好选择；无合法候选返回 None（由上层保留失败样本）。
"""
import os as _os, sys as _sys
import collections
import numpy as np
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))



def missing_uv_corners(FT, faces=None):
    """统计面角中缺失 UV 的数量（OBJ 无 vt 时 load_obj 会用 -1 占位）。"""
    if faces is None:
        faces = range(len(FT))
    n = 0
    for fi in faces:
        for t in FT[int(fi)]:
            if int(t) < 0:
                n += 1
    return n


def require_uv_corners(FT, faces=None):
    """公共 UV 原语前置守卫：零 UV/缺角点时给出明确 ValueError，避免把 -1 当合法索引。"""
    miss = missing_uv_corners(FT, faces)
    if miss:
        raise ValueError(
            "UV 角点缺失（%d 个角点为 -1）：该 OBJ 可能没有 vt（零 UV 白模）；"
            "请先完成 UV 展开/导入再调用 UV 合法性或纹素分析" % miss)


def _tri_area2(pts):
    return ((pts[1][0]-pts[0][0])*(pts[2][1]-pts[0][1])
            - (pts[1][1]-pts[0][1])*(pts[2][0]-pts[0][0]))


def triangle_faces(VT, F, FT, faces=None):
    """扇区三角化 → list of dict(face, fan, vid3, vt3, pts(3x2), area2, area)."""
    if faces is None:
        faces = range(len(F))
    require_uv_corners(FT, faces)
    out = []
    for fi in faces:
        fi = int(fi)
        f = [int(v) for v in F[fi]]
        t = [int(x) for x in FT[fi]]
        for k in range(1, len(f)-1):
            pts = np.array([VT[t[0]], VT[t[k]], VT[t[k+1]]], float)
            a2 = float(_tri_area2(pts))
            out.append(dict(face=fi, fan=k, vid3=(f[0], f[k], f[k+1]),
                            vt3=(t[0], t[k], t[k+1]), pts=pts, area2=a2, area=0.5*abs(a2)))
    return out


def chart_groups_from_corners(F, FT, faces=None):
    """按 (3D顶点, UV角点) 共享关系划 UV chart（与资产既有 chart 口径一致；FT 缝点不合并）。"""
    if faces is None:
        faces = list(range(len(F)))
    faces = [int(x) for x in faces]
    require_uv_corners(FT, faces)
    corner = collections.defaultdict(list)
    for fi in faces:
        for v, t in zip(F[fi], FT[fi]):
            corner[(int(v), int(t))].append(fi)
    from mesh.mesh_topo import lazy_union_find  # 统一并查集实现源
    find, union, _count = lazy_union_find()
    for fi in faces:
        find(fi)
    for lst in corner.values():
        for fi in lst[1:]:
            union(lst[0], fi)
    g = collections.defaultdict(list)
    for fi in faces:
        g[find(fi)].append(fi)
    return sorted([sorted(v) for v in g.values()], key=lambda xs: (len(xs), min(xs)))


def _sat_separated(pts1, pts2, eps=1e-12):
    for pts in (pts1, pts2):
        for e in range(3):
            p = pts[e]; q = pts[(e+1) % 3]
            ex = q[0]-p[0]; ey = q[1]-p[1]
            nx, ny = ey, -ex
            if nx == 0.0 and ny == 0.0:
                continue
            s1 = [nx*(pts1[i][0]-p[0]) + ny*(pts1[i][1]-p[1]) for i in range(3)]
            s2 = [nx*(pts2[i][0]-p[0]) + ny*(pts2[i][1]-p[1]) for i in range(3)]
            if max(s1) <= min(s2) + eps or max(s2) <= min(s1) + eps:
                return True
    return False


def tri_positive_overlap(t1, t2, eps=1e-12, area_tol=1e-12):
    """2D 三角形正面积相交：t1/t2 为 6 元 flat tuple 或 (3,2)。返回 (bool, 相交面积)。

    热路径全部用 Python 标量展开（避免 np.asarray 与逐点 numpy 索引）；外部接口保持不变。
    """
    try:
        a00 = float(t1[0][0]); a01 = float(t1[0][1])
        a10 = float(t1[1][0]); a11 = float(t1[1][1])
        a20 = float(t1[2][0]); a21 = float(t1[2][1])
        b00 = float(t2[0][0]); b01 = float(t2[0][1])
        b10 = float(t2[1][0]); b11 = float(t2[1][1])
        b20 = float(t2[2][0]); b21 = float(t2[2][1])
    except TypeError:
        a00, a01, a10, a11, a20, a21 = (float(v) for v in t1)
        b00, b01, b10, b11, b20, b21 = (float(v) for v in t2)
    a2 = (a10 - a00) * (a21 - a01) - (a11 - a01) * (a20 - a00)
    b2 = (b10 - b00) * (b21 - b01) - (b11 - b01) * (b20 - b00)
    if 0.5 * abs(a2) <= area_tol or 0.5 * abs(b2) <= area_tol:
        return False, 0.0
    for px, py, qx, qy in ((a00, a01, a10, a11), (a10, a11, a20, a21), (a20, a21, a00, a01)):
        ex = qx - px; ey = qy - py
        if ex == 0.0 and ey == 0.0:
            continue
        nx = ey; ny = -ex
        va0 = nx * a00 + ny * a01; va1 = nx * a10 + ny * a11; va2 = nx * a20 + ny * a21
        vb0 = nx * b00 + ny * b01; vb1 = nx * b10 + ny * b11; vb2 = nx * b20 + ny * b21
        amin = va0 if va0 < va1 else va1
        if va2 < amin: amin = va2
        amax = va0 if va0 > va1 else va1
        if va2 > amax: amax = va2
        bmin = vb0 if vb0 < vb1 else vb1
        if vb2 < bmin: bmin = vb2
        bmax = vb0 if vb0 > vb1 else vb1
        if vb2 > bmax: bmax = vb2
        if amax <= bmin + eps or bmax <= amin + eps:
            return False, 0.0
    for px, py, qx, qy in ((b00, b01, b10, b11), (b10, b11, b20, b21), (b20, b21, b00, b01)):
        ex = qx - px; ey = qy - py
        if ex == 0.0 and ey == 0.0:
            continue
        nx = ey; ny = -ex
        va0 = nx * a00 + ny * a01; va1 = nx * a10 + ny * a11; va2 = nx * a20 + ny * a21
        vb0 = nx * b00 + ny * b01; vb1 = nx * b10 + ny * b11; vb2 = nx * b20 + ny * b21
        amin = va0 if va0 < va1 else va1
        if va2 < amin: amin = va2
        amax = va0 if va0 > va1 else va1
        if va2 > amax: amax = va2
        bmin = vb0 if vb0 < vb1 else vb1
        if vb2 < bmin: bmin = vb2
        bmax = vb0 if vb0 > vb1 else vb1
        if vb2 > bmax: bmax = vb2
        if amax <= bmin + eps or bmax <= amin + eps:
            return False, 0.0
    from uv_overlap import clip_area
    ar = float(clip_area((a00, a01, a10, a11, a20, a21), (b00, b01, b10, b11, b20, b21)))
    return (ar > area_tol), ar


def _aabb(pts):
    p0, p1, p2 = pts[0], pts[1], pts[2]
    x0 = float(p0[0]); y0 = float(p0[1])
    x1 = float(p1[0]); y1 = float(p1[1])
    x2 = float(p2[0]); y2 = float(p2[1])
    return (min(x0, x1, x2), max(x0, x1, x2), min(y0, y1, y2), max(y0, y1, y2))


def _find_overlaps_sweep(tris, boxes, area_tol, eps, max_pairs):
    n = len(tris)
    order = sorted(range(n), key=lambda i: (boxes[i][0], boxes[i][2], i))
    active = []
    pairs = []
    pair_area_sum = 0.0
    byface = collections.Counter()
    for i in order:
        x0, x1, y0, y1 = boxes[i]
        active = [j for j in active if boxes[j][1] >= x0 - eps]
        for j in active:
            if len(pairs) >= max_pairs:
                break
            bx0, bx1, by0, by1 = boxes[j]
            if bx1 < x0 - eps or x1 < bx0 - eps or by1 < y0 - eps or y1 < by0 - eps:
                continue
            ok, ar = tri_positive_overlap(tris[j]['pts'], tris[i]['pts'], eps=eps, area_tol=area_tol)
            if not ok:
                continue
            pairs.append((j, i, ar))
            pair_area_sum += ar
            byface[int(tris[j]['face'])] += 1
            byface[int(tris[i]['face'])] += 1
        active.append(i)
    return pairs, pair_area_sum, byface


def _find_overlaps_grid(tris, boxes, area_tol, eps, max_pairs):
    """均匀网格宽相：典型 UV 三角很小，候选只来自同格/相邻格，避免 O(n·active) 扫描。"""
    n = len(boxes)
    minx = min(b[0] for b in boxes); maxx = max(b[1] for b in boxes)
    miny = min(b[2] for b in boxes); maxy = max(b[3] for b in boxes)
    spanx = maxx - minx; spany = maxy - miny
    if spanx <= 0.0 or spany <= 0.0:
        return _find_overlaps_sweep(tris, boxes, area_tol, eps, max_pairs)
    import math
    cell = math.sqrt(spanx * spany / max(1.0, n / 3.0))
    nx = max(1, min(256, int(math.ceil(spanx / cell))))
    ny = max(1, min(256, int(math.ceil(spany / cell))))
    cw = spanx / nx; ch = spany / ny
    cells = {}
    for i, (x0, x1, y0, y1) in enumerate(boxes):
        ix0 = max(0, min(nx - 1, int((x0 - minx) / cw)))
        ix1 = max(0, min(nx - 1, int((x1 - minx) / cw)))
        iy0 = max(0, min(ny - 1, int((y0 - miny) / ch)))
        iy1 = max(0, min(ny - 1, int((y1 - miny) / ch)))
        for iy in range(iy0, iy1 + 1):
            base = iy * nx
            for ix in range(ix0, ix1 + 1):
                cells.setdefault(base + ix, []).append(i)
    pairs = []
    pair_area_sum = 0.0
    byface = collections.Counter()
    seen = set()
    for key in sorted(cells):
        lst = cells[key]
        m = len(lst)
        if m < 2:
            continue
        for ai in range(m - 1):
            i = lst[ai]
            bi = boxes[i]
            for aj in range(ai + 1, m):
                j = lst[aj]
                bj = boxes[j]
                if (bi[1] < bj[0] - eps or bj[1] < bi[0] - eps
                        or bi[3] < bj[2] - eps or bj[3] < bi[2] - eps):
                    continue
                pk = (i, j) if i < j else (j, i)
                if pk in seen:
                    continue
                seen.add(pk)
                ok, ar = tri_positive_overlap(tris[i]['pts'], tris[j]['pts'], eps=eps, area_tol=area_tol)
                if not ok:
                    continue
                pairs.append((i, j, ar))
                pair_area_sum += ar
                byface[int(tris[i]['face'])] += 1
                byface[int(tris[j]['face'])] += 1
                if len(pairs) >= max_pairs:
                    return pairs, pair_area_sum, byface
    return pairs, pair_area_sum, byface


def _find_overlaps_grid_vec(A, boxes, area2, area_tol, eps, max_pairs, faces=None):
    """向量化宽相+窄相：格子分桶 → 去重候选 → AABB 过滤 → 6 轴 SAT 批量分离 → 少量精确面积。

    与 _find_overlaps_grid 判据完全一致（同 eps/area_tol、同“严格正面积”定义），只是把
    逐对 Python 调用换成 numpy 批量：5 万三角的全图扫描从 ~5.7s 降到亚秒级。
    返回 (pairs, pair_area_sum, byface)，pairs 内 (i, j, area) 顺序不与旧实现逐位相同。
    """
    n = len(A)
    x0 = boxes[:, 0]; x1 = boxes[:, 1]; y0 = boxes[:, 2]; y1 = boxes[:, 3]
    minx = float(x0.min()); maxx = float(x1.max())
    miny = float(y0.min()); maxy = float(y1.max())
    spanx = maxx - minx; spany = maxy - miny
    if spanx <= 0.0 or spany <= 0.0:
        return None
    cell = (spanx * spany / max(1.0, n / 3.0)) ** 0.5
    if cell <= 0.0:
        return None
    nx = max(1, min(512, int(np.ceil(spanx / cell))))
    ny = max(1, min(512, int(np.ceil(spany / cell))))
    cw = spanx / nx; ch = spany / ny
    ix0 = np.clip(((x0 - minx) / cw).astype(np.int64), 0, nx - 1)
    ix1 = np.clip(((x1 - minx) / cw).astype(np.int64), 0, nx - 1)
    iy0 = np.clip(((y0 - miny) / ch).astype(np.int64), 0, ny - 1)
    iy1 = np.clip(((y1 - miny) / ch).astype(np.int64), 0, ny - 1)
    cw_cnt = ix1 - ix0 + 1; ch_cnt = iy1 - iy0 + 1
    counts = cw_cnt * ch_cnt
    total = int(counts.sum())
    if total > 12 * n or total > 4000000:
        return None  # 三角极大/极碎时退回旧路径，避免候选爆炸
    idx_all = np.repeat(np.arange(n, dtype=np.int64), counts)
    starts = np.repeat(np.cumsum(counts) - counts, counts)
    k = np.arange(total, dtype=np.int64) - starts
    w = cw_cnt[idx_all]
    cx = ix0[idx_all] + (k % w)
    cy = iy0[idx_all] + (k // w)
    key = cy * nx + cx
    order = np.argsort(key, kind='stable')
    idx_all = idx_all[order]; key = key[order]
    if len(key) < 2:
        return [], 0.0, collections.Counter()
    grp_start = np.flatnonzero(np.r_[True, key[1:] != key[:-1]])
    grp_end = np.r_[grp_start[1:], len(key)]
    sizes = grp_end - grp_start
    pi_list = []; pj_list = []
    for s in np.unique(sizes):
        if s < 2:
            continue
        ai, bj = np.triu_indices(int(s), 1)
        base = grp_start[sizes == s][:, None]
        pi_list.append((base + ai[None, :]).ravel())
        pj_list.append((base + bj[None, :]).ravel())
    if not pi_list:
        return [], 0.0, collections.Counter()
    pi = np.concatenate(pi_list); pj = np.concatenate(pj_list)
    i = idx_all[pi]; j = idx_all[pj]
    lo = np.minimum(i, j); hi = np.maximum(i, j)
    code = np.unique(lo * np.int64(n) + hi)
    i = (code // n).astype(np.int64); j = (code % n).astype(np.int64)
    m = ~((x1[i] < x0[j] - eps) | (x1[j] < x0[i] - eps)
          | (y1[i] < y0[j] - eps) | (y1[j] < y0[i] - eps))
    i = i[m]; j = j[m]
    keep = (area2[i] > 2.0 * area_tol) & (area2[j] > 2.0 * area_tol)
    i = i[keep]; j = j[keep]
    if len(i) == 0:
        return [], 0.0, collections.Counter()
    sep = np.zeros(len(i), bool)
    for side in (0, 1):
        P = A[i] if side == 0 else A[j]
        for e in range(3):
            p = P[:, e, :]; q = P[:, (e + 1) % 3, :]
            nxe = q[:, 1] - p[:, 1]; nye = p[:, 0] - q[:, 0]
            pa = A[i, :, 0] * nxe[:, None] + A[i, :, 1] * nye[:, None]
            pb = A[j, :, 0] * nxe[:, None] + A[j, :, 1] * nye[:, None]
            sep |= (pa.max(1) <= pb.min(1) + eps) | (pb.max(1) <= pa.min(1) + eps)
    i = i[~sep]; j = j[~sep]
    if len(i) == 0:
        return [], 0.0, collections.Counter()
    pairs = []; pair_area_sum = 0.0; byface = collections.Counter()
    lim = int(max_pairs)
    for a, b in zip(i.tolist(), j.tolist()):
        ok, ar = tri_positive_overlap(A[a].ravel().tolist(), A[b].ravel().tolist(),
                                     eps=eps, area_tol=area_tol)
        if not ok:
            continue
        pairs.append((a, b, ar))
        pair_area_sum += ar
        if len(pairs) >= lim:
            break
    if pairs and faces is not None:
        fa = np.asarray(faces, dtype=np.int64)
        ia = np.fromiter((p[0] for p in pairs), np.int64, len(pairs))
        ib = np.fromiter((p[1] for p in pairs), np.int64, len(pairs))
        cnt = np.bincount(np.concatenate([fa[ia], fa[ib]]))
        byface = collections.Counter({int(k): int(v) for k, v in enumerate(cnt) if v})
    return pairs, pair_area_sum, byface


def find_overlaps_arrays(A, area_tol=1e-12, eps=1e-12, max_pairs=100000):
    """直接吃 (n,3,2) 坐标数组的重叠检测，省掉三角字典构建（调用方已有批量坐标时用）。

    返回 (pairs, pair_area_sum, byface)；pairs 为 [(i, j, area)]，与 find_overlaps 判据一致。
    """
    n = len(A)
    if n == 0:
        return [], 0.0, collections.Counter()
    A = np.asarray(A, dtype=np.float64)
    bv, a2 = _boxes_and_area2(A)
    got = _find_overlaps_grid_vec(A, bv, a2, area_tol, eps, max_pairs)
    if got is not None:
        return got
    boxes = [_aabb(A[i]) for i in range(n)]
    tris = [dict(face=i, gi=0, pts=A[i]) for i in range(n)]
    return _find_overlaps_grid(tris, boxes, area_tol, eps, max_pairs)


def _boxes_and_area2(A):
    x0 = A[:, :, 0].min(1); x1 = A[:, :, 0].max(1)
    y0 = A[:, :, 1].min(1); y1 = A[:, :, 1].max(1)
    a2 = ((A[:, 1, 0] - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1])
          - (A[:, 1, 1] - A[:, 0, 1]) * (A[:, 2, 0] - A[:, 0, 0]))
    return np.stack([x0, x1, y0, y1], 1), np.abs(a2)

def find_overlaps(tris, area_tol=1e-12, eps=1e-12, max_pairs=100000):
    """精确重叠检测；返回 (pairs, pair_area_sum, pair_area_by_face)。

    小集合走 sweep-line（单 chart 通常 <256 三角，低开销）；大集合走均匀网格宽相降低 AABB 候选数。
    """
    n = len(tris)
    if n == 0:
        return [], 0.0, collections.Counter()
    boxes = [_aabb(t['pts']) for t in tris]
    if n >= 256:
        try:
            A = np.asarray([t['pts'] for t in tris], dtype=np.float64)
            if A.shape == (n, 3, 2):
                bv, a2 = _boxes_and_area2(A)
                got = _find_overlaps_grid_vec(A, bv, a2, area_tol, eps, max_pairs,
                                              faces=[t['face'] for t in tris])
                if got is not None:
                    return got
        except Exception:
            pass
        return _find_overlaps_grid(tris, boxes, area_tol, eps, max_pairs)
    return _find_overlaps_sweep(tris, boxes, area_tol, eps, max_pairs)



def face_orientation_parity(F, faces):
    """3D 面绕序一致性：返回每面相对局部规范绕序的翻转位（1=与多数反向）、异常边、连通分量。

    在不可定向/非流形边（>2 面共享）上不做传播；每个边连通分量按少数服从多数归一化，
    使 reversed_faces 数量最少。该结果用于把“3D 白模局部绕序反”与“UV 映射折返”分开。
    """
    faces = [int(x) for x in faces]
    edge = collections.defaultdict(list)
    for fi in faces:
        f = [int(v) for v in F[fi]]
        n = len(f)
        for k in range(n):
            a, b = f[k], f[(k + 1) % n]
            edge[(a, b) if a < b else (b, a)].append((fi, a, b))
    adj = collections.defaultdict(list)
    bad = []
    nonman = []
    for k, lst in edge.items():
        if len(lst) == 2:
            (f1, a1, b1), (f2, a2, b2) = lst
            same = (a1 == a2 and b1 == b2)
            if same:
                bad.append(k)
            rel = 1 if same else 0
            adj[f1].append((f2, rel)); adj[f2].append((f1, rel))
        elif len(lst) > 2:
            nonman.append((k, [x[0] for x in lst]))
    par = {}
    comps = 0
    for st0 in faces:
        if st0 in par:
            continue
        comps += 1
        par[st0] = 0; st = [st0]; members = [st0]
        while st:
            u = st.pop()
            for v, rel in adj[u]:
                w = par[u] ^ rel
                if v not in par:
                    par[v] = w; members.append(v); st.append(v)
        ones = sum(par[x] for x in members)
        if ones > len(members) - ones:
            for x in members:
                par[x] ^= 1
    reversed_faces = {fi for fi, p in par.items() if p == 1}
    return par, bad, nonman, reversed_faces, comps

def audit_faces(V, VT, F, FT, faces=None, zero_tol=1e-12, area_tol=1e-12, eps=1e-12,
                include_pairs=True, check_overlaps=True):
    """单 chart/面集合精确合法性审计（局部翻转 + 精确正面积重叠）。V 仅用于 3D 面积权重（可为 None）。

    check_overlaps=False 时跳过本集合内的 find_overlaps（供 whole_atlas_audit 复用全图重叠结果，
    避免同一重叠对按 chart + 全图各算一次）；此时返回的 overlap_* 字段为 0/空。
    """
    if faces is None:
        faces = list(range(len(F)))
    faces = [int(x) for x in faces]
    require_uv_corners(FT, faces)
    tris = triangle_faces(VT, F, FT, faces)
    flipped_tri = [i for i, t in enumerate(tris) if t['area2'] < -zero_tol]
    deg_tri = [i for i, t in enumerate(tris) if abs(t['area2']) <= zero_tol]
    par, bad_edges, nonman_edges, reversed_winding, edge_comps = face_orientation_parity(F, faces)
    mixed_faces = set(); flipped_faces = set(); face_signs = collections.defaultdict(list)
    for i, t in enumerate(tris):
        fi = t['face']; face_signs[fi].append(t['area2'])
        if t['area2'] < -zero_tol:
            flipped_faces.add(fi)
    for fi, signs in face_signs.items():
        if any(x < -zero_tol for x in signs) and any(x > zero_tol for x in signs):
            mixed_faces.add(fi)
    # canonical：扣掉 3D 绕序局部反置后的几何翻转（UV 映射相对一致曲面朝向）
    canon_signs = collections.defaultdict(list)
    for fi, signs in face_signs.items():
        mul = -1.0 if fi in reversed_winding else 1.0
        canon_signs[fi] = [mul * x for x in signs]
    canonical_flipped = {fi for fi, signs in canon_signs.items() if any(x < -zero_tol for x in signs)}
    canonical_mixed = set()
    for fi, signs in canon_signs.items():
        if any(x < -zero_tol for x in signs) and any(x > zero_tol for x in signs):
            canonical_mixed.add(fi)
    canonical_total_signed = float(sum(sum(signs) for signs in canon_signs.values())) * 0.5
    total_signed = float(sum(t['area2'] for t in tris)) * 0.5
    total_abs = float(sum(t['area'] for t in tris))
    if check_overlaps:
        pairs, pair_area_sum, byface = find_overlaps(tris, area_tol=area_tol, eps=eps)
    else:
        pairs, pair_area_sum, byface = [], 0.0, {}
    overlap_faces = sorted(int(fi) for fi in byface)
    flip_area = 0.0
    if V is not None:
        V = np.asarray(V, float)
        for t in tris:
            if t['face'] in flipped_faces:
                p = [V[int(v)] for v in t['vid3']]
                flip_area += 0.5 * float(np.linalg.norm(np.cross(p[1]-p[0], p[2]-p[0])))
    out = dict(faces=len(faces), triangles=len(tris), flipped_faces=len(flipped_faces),
               flipped_triangles=len(flipped_tri), degenerate_triangles=len(deg_tri),
               mixed_sign_faces=len(mixed_faces), total_signed_area=total_signed,
               total_abs_area=total_abs, whole_island_mirrored=bool(len(tris) > 0 and total_signed < 0.0),
               winding_bad_edges=len(bad_edges), winding_nonmanifold_edges=len(nonman_edges),
               winding_reversed_faces=len(reversed_winding), edge_components=edge_comps,
               canonical_flipped_faces=len(canonical_flipped),
               canonical_flipped_face_ids=sorted(int(x) for x in canonical_flipped),
               canonical_mixed_sign_faces=len(canonical_mixed),
               canonical_mixed_sign_face_ids=sorted(int(x) for x in canonical_mixed),
               canonical_total_signed_area=canonical_total_signed,
               canonical_whole_island_mirrored=bool(len(tris) > 0 and canonical_total_signed < 0.0),
               winding_reversed_face_ids=sorted(int(x) for x in reversed_winding),
               flip_uv_area=sum(0.5*abs(t['area2']) for t in tris if t['face'] in flipped_faces),
               flip_uv_area_frac=sum(0.5*abs(t['area2']) for t in tris if t['face'] in flipped_faces) / max(total_abs, 1e-15),
               canonical_flip_uv_area=sum(0.5*abs(t['area2']) for t in tris if t['face'] in canonical_flipped),
               canonical_flip_uv_area_frac=sum(0.5*abs(t['area2']) for t in tris if t['face'] in canonical_flipped) / max(total_abs, 1e-15),
               flip_3d_area_mm2=flip_area*1e6 if V is not None else None,
               overlap_pairs=len(pairs), overlap_pair_area=float(pair_area_sum),
               overlap_pair_area_frac_of_uv=pair_area_sum / max(total_abs, 1e-15),
               overlap_faces=len(overlap_faces),
               flipped_face_ids=sorted(int(x) for x in flipped_faces),
               mixed_sign_face_ids=sorted(int(x) for x in mixed_faces),
               overlap_face_ids=overlap_faces,
               face_overlap_counts={int(k): int(v) for k, v in sorted(byface.items())})
    if include_pairs:
        out['overlap_pairs_detail']=[dict(tri_a=int(a), tri_b=int(b), face_a=int(tris[a]['face']),
                                          face_b=int(tris[b]['face']), area=float(ar)) for a,b,ar in pairs]
    return out


def pick_legal_candidate(candidates, prefer='least_distortion', distortion_key='dist_p95'):
    """合法候选回退：只在 legal=True 中选；prefer in ('least_distortion','least_area','first')."""
    legal = [c for c in candidates if c.get('legal')]
    if not legal:
        return None
    if prefer == 'first':
        return legal[0]
    if prefer == 'least_area':
        return min(legal, key=lambda c: (c.get('area', 0.0), c.get(distortion_key, 0.0)))
    return min(legal, key=lambda c: (c.get(distortion_key, 1e9), c.get('area', 0.0)))
