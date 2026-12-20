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
import collections
import numpy as np
from core import uv_geom as _geom
from core import uv_params as _uv_params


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
    return _geom.tri_area2(pts[0][0], pts[0][1], pts[1][0], pts[1][1], pts[2][0], pts[2][1])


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
    if faces is None: faces = list(range(len(F)))
    faces = [int(x) for x in faces]
    require_uv_corners(FT, faces)
    corner = collections.defaultdict(list)
    for fi in faces:
        for v, t in zip(F[fi], FT[fi]):
            corner[(int(v), int(t))].append(fi)
    from core.mesh_topo import lazy_union_find  # 统一并查集实现源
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
            ln = (nx*nx + ny*ny) ** 0.5
            if ln == 0.0:
                continue
            # 法向归一化：否则投影 s 带边长量纲（L·距离），eps 会对微米级三角
            # 变成“放行阈值”——1e-6 网格上真实存在的 0.1~0.4×tol 浅重叠会被宽相误判分离。
            nx, ny = nx / ln, ny / ln
            s1 = [nx*(pts1[i][0]-p[0]) + ny*(pts1[i][1]-p[1]) for i in range(3)]
            s2 = [nx*(pts2[i][0]-p[0]) + ny*(pts2[i][1]-p[1]) for i in range(3)]
            if max(s1) <= min(s2) + eps or max(s2) <= min(s1) + eps:
                return True
    return False


def tri_positive_overlap(t1, t2, eps=1e-12, area_tol=1e-12):
    """2D 三角形正面积相交：t1/t2 为 6 元 flat tuple 或 (3,2)。返回 (bool, 相交面积)。"""
    a = np.asarray(t1, float)
    b = np.asarray(t2, float)
    if a.ndim == 1: a = a.reshape(3, 2)
    if b.ndim == 1: b = b.reshape(3, 2)
    a2 = float(_tri_area2(a)); b2 = float(_tri_area2(b))
    if 0.5*abs(a2) <= area_tol or 0.5*abs(b2) <= area_tol:
        return False, 0.0
    if _sat_separated(a, b, eps=eps):
        return False, 0.0
    from core.uv_overlap import clip_area
    flat = lambda p: (p[0,0], p[0,1], p[1,0], p[1,1], p[2,0], p[2,1])
    ar = float(clip_area(flat(a), flat(b)))
    return (ar > area_tol), ar


def _aabb(pts):
    return (float(pts[:, 0].min()), float(pts[:, 0].max()),
            float(pts[:, 1].min()), float(pts[:, 1].max()))


def _sat_axes(flat):
    """预计算三角 3 条边法向（归一化）与自身在该法向的投影区间，供 find_overlaps 内联 SAT 快速判离。
    轴元组 (nx, ny, px, py, lo, hi)：投影相对边起点 p=(px,py)，与 _sat_separated 同口径。"""
    x0, y0, x1, y1, x2, y2 = flat
    out = []
    for e in range(3):
        if e == 0:
            px, py, qx, qy = x0, y0, x1, y1
        elif e == 1:
            px, py, qx, qy = x1, y1, x2, y2
        else:
            px, py, qx, qy = x2, y2, x0, y0
        ex = qx - px; ey = qy - py
        nx, ny = ey, -ex
        ln = (nx * nx + ny * ny) ** 0.5
        if ln == 0.0:
            continue
        nx /= ln; ny /= ln
        s0 = nx * (x0 - px) + ny * (y0 - py)
        s1 = nx * (x1 - px) + ny * (y1 - py)
        s2 = nx * (x2 - px) + ny * (y2 - py)
        if s0 < s1:
            lo, hi = s0, s1
        else:
            lo, hi = s1, s0
        if s2 < lo:
            lo = s2
        elif s2 > hi:
            hi = s2
        out.append((nx, ny, px, py, lo, hi))
    return out


DEFAULT_MAX_OVERLAP_PAIRS = 100_000


def _prefetch_overlap_data(tris, area_tol, second_tol):
    """预取扁平面片坐标、bbox、面积资格、SAT 轴并按 minx 排序扫描顺序。"""
    faces_l = [int(t['face']) for t in tris]
    flat_l = []; boxes = []; area2 = []
    for t in tris:
        f = tuple(t['pts'].ravel().tolist())
        flat_l.append(f)
        x0, x1 = (f[0], f[2]) if f[0] < f[2] else (f[2], f[0])
        if f[4] < x0:
            x0 = f[4]
        elif f[4] > x1:
            x1 = f[4]
        y0, y1 = (f[1], f[3]) if f[1] < f[3] else (f[3], f[1])
        if f[5] < y0:
            y0 = f[5]
        elif f[5] > y1:
            y1 = f[5]
        boxes.append((x0, x1, y0, y1))
        area2.append((f[2] - f[0]) * (f[5] - f[1]) - (f[3] - f[1]) * (f[4] - f[0]))
    eligible = [0.5 * abs(a2) > area_tol for a2 in area2]
    dual = second_tol is not None
    tol2 = float(second_tol) if dual else None
    if dual and tol2 < area_tol:
        raise ValueError('second_tol must be >= area_tol')
    eligible2 = [0.5 * abs(a2) > tol2 for a2 in area2] if dual else None
    sat_l = [_sat_axes(f) if eligible[i] else None for i, f in enumerate(flat_l)]
    x1s = [b[1] for b in boxes]
    order = sorted([i for i in range(len(tris)) if eligible[i]],
                   key=lambda i: (boxes[i][0], boxes[i][2], i))
    return dict(faces_l=faces_l, flat_l=flat_l, boxes=boxes, eligible=eligible,
                eligible2=eligible2, sat_l=sat_l, x1s=x1s, order=order,
                dual=dual, tol2=tol2)


def _build_overlap_grid(boxes, order, eps):
    """自适应二维均匀网格宽相；不适合时返回 grid_ok=False 回退 sweep-line。"""
    m = len(order)
    grid_ok = False
    cell = 0.0
    spans = []
    cells = {}
    if m >= 64:
        exts = sorted(max(boxes[i][1] - boxes[i][0], boxes[i][3] - boxes[i][2]) for i in order)
        med = exts[m // 2]
        # 先用 2×中位格宽；若存在跨 >64 格的长尾大三角，粗化到 4×再试一次（仍超格则回退 sweep）。
        for mult in (2.0, 4.0):
            cell = mult * med
            spans = []
            if cell <= 0.0:
                continue
            grid_ok = True
            for i in order:
                x0, x1, y0, y1 = boxes[i]
                cx0 = int(x0 // cell); cx1 = int(x1 // cell)
                cy0 = int(y0 // cell); cy1 = int(y1 // cell)
                if cx1 - cx0 + 1 > 64 or cy1 - cy0 + 1 > 64:
                    grid_ok = False
                    break
                spans.append((cx0, cx1, cy0, cy1))
            if grid_ok:
                break
    if grid_ok:
        # 前缀探测：高密度图集里格内候选去重/排序开销会超过 sweep active 列表，
        # 取前 min(m,500) 个三角按同一网格统计平均候选数，>64 则回退 sweep（只影响速度，不影响结果）。
        probe_cells = {}
        probe_cand = 0
        pk = min(m, 500)
        for r in range(pk):
            i = order[r]
            x0, x1, y0, y1 = boxes[i]
            qx0 = int((x0 - eps) // cell); qx1 = int((x1 + eps) // cell)
            qy0 = int((y0 - eps) // cell); qy1 = int((y1 + eps) // cell)
            seen = set()
            for cx in range(qx0, qx1 + 1):
                for cy in range(qy0, qy1 + 1):
                    lst = probe_cells.get((cx, cy))
                    if lst:
                        for jr in lst:
                            if jr not in seen:
                                seen.add(jr); probe_cand += 1
            cx0, cx1, cy0, cy1 = spans[r]
            for cx in range(cx0, cx1 + 1):
                for cy in range(cy0, cy1 + 1):
                    key = (cx, cy)
                    lst = probe_cells.get(key)
                    if lst is None:
                        probe_cells[key] = [r]
                    else:
                        lst.append(r)
        if probe_cand > 64 * pk:
            grid_ok = False
    if grid_ok:
        mincy = min(sp[2] for sp in spans)
        maxcy = max(sp[3] for sp in spans)
        stride = maxcy - mincy + 1
        seen_marks = [0] * m
        return dict(grid_ok=True, cell=cell, spans=spans, cells=cells,
                    stride=stride, seen_marks=seen_marks)
    return dict(grid_ok=False, cell=cell)


def _grid_candidates(grid, token, box, eps):
    """取网格宽相中与当前 bbox 相交的已插入行秩，按秩升序去重。"""
    cell = grid["cell"]; stride = grid["stride"]; seen_marks = grid["seen_marks"]; cells = grid["cells"]
    x0, x1, y0, y1 = box
    qx0 = int((x0 - eps) // cell); qx1 = int((x1 + eps) // cell)
    qy0 = int((y0 - eps) // cell); qy1 = int((y1 + eps) // cell); cands = []
    for cx in range(qx0, qx1 + 1):
        base = cx * stride
        for cy in range(qy0, qy1 + 1):
            lst = cells.get(base + cy)
            if lst:
                for jr in lst:
                    if seen_marks[jr] != token:
                        seen_marks[jr] = token; cands.append(jr)
    if len(cands) > 1:
        cands.sort()
    return cands


def _grid_insert_row(grid, r):
    """把已扫描行秩插入其覆盖的所有网格单元，供后续三角查询。"""
    spans = grid["spans"]; cells = grid["cells"]; stride = grid["stride"]
    cx0, cx1, cy0, cy1 = spans[r]
    for cx in range(cx0, cx1 + 1):
        base = cx * stride
        for cy in range(cy0, cy1 + 1):
            key = base + cy; lst = cells.get(key)
            if lst is None:
                cells[key] = [r]
            else:
                lst.append(r)


def _scan_overlap_rows(data, grid, cfg):
    """按已插入秩扫描候选对，执行 bbox/SAT/clip 精确判定并累计结果。"""
    flat_l = data["flat_l"]; boxes = data["boxes"]; order = data["order"]
    sat_l = data["sat_l"]; eligible2 = data["eligible2"]; x1s = data["x1s"]
    faces_l = data["faces_l"]; dual = data["dual"]; tol2 = data["tol2"]
    area_tol = cfg["area_tol"]; eps = cfg["eps"]; max_pairs = cfg["max_pairs"]
    hard_cap = cfg["hard_cap"]; group_ids = cfg["group_ids"]
    clip_area_pre = cfg["clip_area_pre"]; clip_prep = cfg["clip_prep"]
    grid_ok = grid["grid_ok"]
    pairs = []; pair_area_sum = 0.0; byface = collections.Counter(); npairs = 0
    if dual:
        pairs2 = []; pair_area_sum2 = 0.0; byface2 = collections.Counter(); npairs2 = 0
    active = []; grid_tok = 0
    for r, i in enumerate(order):
        act1 = not hard_cap or npairs < max_pairs
        strict_open = dual and (not hard_cap or npairs2 < max_pairs)
        if not act1 and not strict_open:
            break
        act2 = strict_open and eligible2[i]
        x0, x1, y0, y1 = boxes[i]
        fi = flat_l[i]; sat_i = sat_l[i]
        ix0, iy0, ix1, iy1, ix2, iy2 = fi
        if grid_ok:
            grid_tok += 1
            cand_iter = _grid_candidates(grid, grid_tok, (x0, x1, y0, y1), eps)
        else:
            # drop boxes with maxx < x0 - eps
            active = [j for j in active if x1s[j] >= x0 - eps]
            cand_iter = active
        clip_pre_i = None
        for jr in (cand_iter if act1 or act2 else ()):
            j = order[jr] if grid_ok else jr
            if group_ids is not None and group_ids[i] == group_ids[j]:
                continue
            bx0, bx1, by0, by1 = boxes[j]
            if bx1 < x0 - eps or x1 < bx0 - eps or by1 < y0 - eps or y1 < by0 - eps:
                continue
            # SAT：先 j 的 3 条轴（i 的 3 点投影 vs j 自投影区间），再 i 的 3 条轴
            separated = False
            for nx, ny, px, py, lo_j, hi_j in sat_l[j]:
                s0 = nx * (ix0 - px) + ny * (iy0 - py)
                s1 = nx * (ix1 - px) + ny * (iy1 - py)
                s2 = nx * (ix2 - px) + ny * (iy2 - py)
                lo = s0 if s0 < s1 else s1
                hi = s1 if s0 < s1 else s0
                if s2 < lo:
                    lo = s2
                elif s2 > hi:
                    hi = s2
                if hi_j <= lo + eps or hi <= lo_j + eps:
                    separated = True
                    break
            if separated:
                continue
            fj = flat_l[j]
            jx0, jy0, jx1, jy1, jx2, jy2 = fj
            for nx, ny, px, py, lo_i, hi_i in sat_i:
                s0 = nx * (jx0 - px) + ny * (jy0 - py)
                s1 = nx * (jx1 - px) + ny * (jy1 - py)
                s2 = nx * (jx2 - px) + ny * (jy2 - py)
                lo = s0 if s0 < s1 else s1
                hi = s1 if s0 < s1 else s0
                if s2 < lo:
                    lo = s2
                elif s2 > hi:
                    hi = s2
                if hi_i <= lo + eps or hi <= lo_i + eps:
                    separated = True
                    break
            if separated:
                continue
            if clip_pre_i is None:
                clip_pre_i = clip_prep(fi)
            ar = float(clip_area_pre(fj, clip_pre_i))
            if ar <= area_tol:
                continue
            if not dual:
                pairs.append((j, i, ar))
                pair_area_sum += ar
                byface[faces_l[j]] += 1
                byface[faces_l[i]] += 1
                npairs += 1
                if npairs >= max_pairs:
                    break
            else:
                if act1:
                    pairs.append((j, i, ar))
                    pair_area_sum += ar
                    byface[faces_l[j]] += 1
                    byface[faces_l[i]] += 1
                    npairs += 1
                    if npairs >= max_pairs:
                        act1 = False
                if act2 and eligible2[j] and ar > tol2:
                    pairs2.append((j, i, ar))
                    pair_area_sum2 += ar
                    byface2[faces_l[j]] += 1
                    byface2[faces_l[i]] += 1
                    npairs2 += 1
                    if npairs2 >= max_pairs:
                        act2 = False
                if not act1 and not act2:
                    break
        if grid_ok:
            _grid_insert_row(grid, r)
        else:
            active.append(i)
    if dual:
        return pairs, pair_area_sum, byface, pairs2, pair_area_sum2, byface2
    return pairs, pair_area_sum, byface


def find_overlaps(tris, area_tol=1e-12, eps=1e-12,
                  max_pairs=DEFAULT_MAX_OVERLAP_PAIRS, second_tol=None, *, hard_cap=False, group_ids=None):
    """sweep-line 精确重叠检测；返回 (pairs, pair_area_sum, pair_area_by_face).

    性能（2026-12-19）：50k 三角全集实测 4.6s → ~2s；蛋糕 final 逐 chart 回退 48s → ~10s：
      · 循环内不再每对调 tri_positive_overlap（每次重算 area2/np.asarray），预取 pts/area2/flat 复用；
      · 去掉内层循环每对调 len(pairs) 的 11M 次开销，改用计数到 max_pairs 才 break；
      · 面积不足（0.5|area2| <= area_tol）的三角预先剔除出扫描候选（等价于 tri_positive_overlap 的早退）；
      · SAT 轴法向与自投影区间预计算（_sat_axes），内层单次判离手写展开，不再每对建投影 list / 调 max/min。
    hard_cap=True 时各阈值分别保留扫描顺序的前 max_pairs 对，面积和面计数对应所保留的对。
    达到上限不能断言完整；默认保留旧版按行截断行为。
    group_ids 与 tris 一一对应；指定时只查询不同组的重叠。
    """
    if hard_cap and max_pairs <= 0:
        raise ValueError('max_pairs must be positive')
    n = len(tris)
    if group_ids is not None and len(group_ids) != n:
        raise ValueError('group_ids must correspond to tris')
    if n < 2:
        if second_tol is not None:
            return [], 0.0, collections.Counter(), [], 0.0, collections.Counter()
        return [], 0.0, collections.Counter()
    from core.uv_overlap import clip_area_pre, clip_prep
    data = _prefetch_overlap_data(tris, area_tol, second_tol)
    grid = _build_overlap_grid(data["boxes"], data["order"], eps)
    cfg = dict(area_tol=area_tol, eps=eps, max_pairs=max_pairs, hard_cap=hard_cap,
               group_ids=group_ids, clip_area_pre=clip_area_pre, clip_prep=clip_prep)
    return _scan_overlap_rows(data, grid, cfg)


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

_AUDIT_FACES_DEFAULTS = {"zero_tol": 1e-12, "area_tol": 1e-12, "eps": 1e-12, "include_pairs": True, "zero_tol_rel": None, "compute_overlaps": True}
normalize_audit_faces_params = _uv_params.make_param_normalizer(_AUDIT_FACES_DEFAULTS, "audit_faces")


def audit_faces(V, VT, F, FT, faces=None, params=None, **overrides):
    """单 chart/面集合精确合法性审计（局部翻转 + 精确正面积重叠）。V 仅用于 3D 面积权重（可为 None）。

    compute_overlaps=False 跳过 find_overlaps，overlap_* 返回 0/空且无 detail（供
    whole_atlas_audit 回填）；exact_legal 依赖 overlap_pairs，调用方须自行回填。
    可选参数由 params 映射或关键字覆盖传入（normalize_audit_faces_params 校验）。
    """
    cfg = normalize_audit_faces_params(params, **overrides)
    zero_tol, area_tol, eps, include_pairs, zero_tol_rel, compute_overlaps = (cfg["zero_tol"], cfg["area_tol"], cfg["eps"], cfg["include_pairs"], cfg["zero_tol_rel"], cfg["compute_overlaps"])
    if faces is None:
        faces = list(range(len(F)))
    faces = [int(x) for x in faces]
    require_uv_corners(FT, faces)
    tris = triangle_faces(VT, F, FT, faces)
    # zero_tol_rel：把退化阈值改为与 chart 自身 UV 面积成比例（绝对面积门槛的尺度不变替代），
    # 使“同一份 UV 等比缩放前后的合法性结论”保持一致；None 时保持纯绝对阈值语义。
    if zero_tol_rel is not None:
        _rel = float(zero_tol_rel)
        if _rel < 0:
            raise ValueError('zero_tol_rel must be >= 0')
        _Aabs = float(sum(t['area'] for t in tris))
        zero_tol_eff = _rel * _Aabs if (_Aabs > 0.0 and _rel > 0.0) else float(zero_tol)
    else:
        zero_tol_eff = float(zero_tol)
    zero_tol = zero_tol_eff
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
    if compute_overlaps:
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
    out = dict(faces=len(faces), triangles=len(tris), zero_tol_eff=float(zero_tol_eff), zero_tol_rel=zero_tol_rel,
               flipped_faces=len(flipped_faces),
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


def exact_legal(r):
    """严格合法：canonical/raw 翻面=0、UV 退化=0、正面积重叠=0、整岛镜像=False。"""
    return (int(r.get('canonical_flipped_faces', 0)) == 0
            and int(r.get('flipped_faces', 0)) == 0
            and int(r.get('degenerate_triangles', 0)) == 0
            and int(r.get('overlap_pairs', 0)) == 0
            and not bool(r.get('canonical_whole_island_mirrored', False))
            and not bool(r.get('whole_island_mirrored', False)))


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
