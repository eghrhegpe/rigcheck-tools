# -*- coding: utf-8 -*-
"""uv_legalize.py — 可跨资产复用的 UV 生成/合法化原语（精确审计驱动，不绑主线资产）。

流程（零 UV 白模先在 G2 网页 UV 产出候选图集后使用）：
  partition_chart_legal  : 对精确审计不通过的 chart，按 UV/3D 邻接贪心合并面，只在联合体精确合法时合并；
                           把非法 chart 拆成若干合法子 chart（保留原 UV 坐标，不改形状）。
  partition_chart_spatial: 对大型非法 chart 按 3D 面心 PCA 主轴中位递归二分，直到每片精确合法（O(N log N) 级切分）。
  repair_illegal_charts  : 整图预修复：合法 chart 保留，中等 chart 邻接贪心合并拆片、大 chart 空间递归拆分，
                           单面负面积/退化用正面积 UV 修复，并给每个 chart 分配独立 VT id；供 pipeline 自动调用。
  align_vertices_by_vt   : 按 (3D 顶点, VT id) 展开为 V/VT 等长网格，满足 xatlas add_mesh(uvs=) 输入约束。
  split_charts_to_seams  : 按子 chart 复制 V/VT 缝点，写出可直接进 xatlas/Blender 重排料的三角网格。
  xatlas_pack_existing   : 用 xatlas 原生 packer 重排已有 UV（add_mesh + use_input_mesh_uvs），不重展；
                           记录 atlas 宽高，并按 max(width,height) 方形 letterbox 保持形状（不非等比拉伸）。
  canonicalize_whole_negative_charts : xatlas 会镜像部分 chart，按 bbox 反射回正朝向（面积/形状不变）。
  relocate_cross_uv_overlaps : 对残余跨 chart 微小重叠，优先平移小 chart 到空闲区（面积不变），放不下才收缩。
  resolve_cross_uv_overlaps : 兼容入口：对残余跨 chart 微小重叠做去重后的最小缩放搜索。
  fill_zero_uv_faces     : 把超小/零 UV 面（xatlas 可能丢弃）作为微三角放进预留条带，保证面数不丢。
  fill_zero_uv_faces_free : 优先把零 UV 微面放进既有图集空闲位置（不缩放既有图集），候选位置做精确三角
                           相交复核（避免薄片三角在栅格占位中漏画导致压入重叠）。
  whole_atlas_audit      : 逐 chart 精确审计聚合 + 全图精确重叠（跨 chart 也计入），并列出 bad_chart_ids。
  converge_atlas_legality: 后置闭环收敛：审计→拆分 chart 内非法图（含 xatlas 亚像素重叠）→平移/缩放跨图重叠→复审计。
  final_audit_gate       : 最终精确审计门禁，audit_legal=False 时显式抛 RuntimeError（不静默落盘）。
  legalize_atlas_pipeline: 端到端编排：拆非法 chart → 拆缝 → xatlas 原生重排料（保形）→ 整岛回正 →
                           碰撞无损平移/回退缩放 → 缺面补位 → 后置闭环收敛 → 最终审计门禁（不绑资产路径）。
所有判定复用 uv_injectivity；精确 2D 重叠是最终合法性判据，栅格仅诊断。
"""
import collections
import time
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


def _audit_is_legal(V, VT, F, FT, faces, zero_tol=1e-12, area_tol=1e-12, eps=1e-12,
                    include_pairs=False, check_overlaps=True, fast=True):
    """单面集合合法性：先走向量化充分预检（True 必合法，无假阳性），否则交回完整 audit_faces。

    2026-12-19（第十二轮）：repair/partition 递归会对 60–500 面的大 chart 子集反复审计
    （常服-v2 共 141 次 ~0.93s）；其中相当部分实际合法（二分切出的干净半片、合并候选），
    预检命中即可跳过逐三角 dict/边表/精确重叠的完整审计，结果与 exact_legal(audit_faces(...)) 一致。
    """
    if fast and check_overlaps and inj.faces_fast_legal(
            V, VT, F, FT, faces, zero_tol=zero_tol, area_tol=area_tol, eps=eps):
        return True
    r = inj.audit_faces(V, VT, F, FT, faces, zero_tol=zero_tol, area_tol=area_tol, eps=eps,
                        include_pairs=include_pairs, check_overlaps=check_overlaps)
    return exact_legal(r)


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
    for fi in faces:
        find(fi)

    # 快路径（全三角面）：贪心合并只需判定两份当前合法子 chart 的并是否仍合法。
    # 两个合法子图各自 canonical/raw flipped=0 且三角形正面积 ⇒ 并的翻面/退化/整岛镜像只会
    # 由跨边绕序不一致引入；重叠只会由跨子图的新三角对产生。逐边绕序 + 跨三角精确 SAT
    # 与 audit_faces(union) 等价，但每次合并只查较小一侧，避免 1 万次全量 fan/parity/sweep 重建。
    if all(len(F[fi]) == 3 for fi in faces) and all(len(set(int(v) for v in F[fi])) == 3 for fi in faces):
        inj.require_uv_corners(FT, faces)
        pdata = {}
        for fi in faces:
            f = [int(v) for v in F[fi]]
            t = [int(x) for x in FT[fi]]
            p0 = VT[t[0]]; p1 = VT[t[1]]; p2 = VT[t[2]]
            x0 = float(p0[0]); y0 = float(p0[1])
            x1 = float(p1[0]); y1 = float(p1[1])
            x2 = float(p2[0]); y2 = float(p2[1])
            a2 = (x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0)
            ed = {}
            for k in range(3):
                u = f[k]; v = f[(k + 1) % 3]
                if u < v:
                    ed[(u, v)] = 1
                else:
                    ed[(v, u)] = -1
            pdata[fi] = dict(
                pts=(x0, y0, x1, y1, x2, y2), a2=a2,
                bbox=(min(x0, x1, x2), max(x0, x1, x2), min(y0, y1, y2), max(y0, y1, y2)),
                edges=set(ed), single=ed)
        comps = {}
        for fi in faces:
            pd = pdata[fi]
            if pd['a2'] > zero_tol:
                comps[fi] = dict(members=[fi], bbox=pd['bbox'], edges=set(pd['edges']),
                                 single=dict(pd['single']), legal=True)
            else:
                # 负面积/退化单面与任何邻面合并都仍含该非法三角形，直接保留单面待后续修复
                comps[fi] = dict(members=[fi], legal=False)
        for (fa, fb), _w in order:
            ra, rb = find(fa), find(fb)
            if ra == rb:
                continue
            ca = comps.get(ra); cb = comps.get(rb)
            if ca is None or cb is None or not (ca['legal'] and cb['legal']):
                continue
            sa = ca['single']; sb = cb['single']
            if len(sa) <= len(sb):
                bad = any((sb.get(e) == d) for e, d in sa.items())
            else:
                bad = any((sa.get(e) == d) for e, d in sb.items())
            if bad:
                continue
            ba = ca['bbox']; bb = cb['bbox']
            if not (ba[1] < bb[0] - eps or bb[1] < ba[0] - eps
                    or ba[3] < bb[2] - eps or bb[3] < ba[2] - eps):
                A = ca['members']; B = cb['members']
                if len(A) > len(B):
                    A, B = B, A
                hit = False
                for fi in A:
                    bi = pdata[fi]['bbox']; ti = pdata[fi]['pts']
                    for fj in B:
                        bj = pdata[fj]['bbox']
                        if (bi[1] < bj[0] - eps or bj[1] < bi[0] - eps
                                or bi[3] < bj[2] - eps or bj[3] < bi[2] - eps):
                            continue
                        ok, _ar = inj.tri_positive_overlap(ti, pdata[fj]['pts'], eps=eps, area_tol=area_tol)
                        if ok:
                            hit = True; break
                    if hit:
                        break
                if hit:
                    continue
            ea = ca['edges']; eb = cb['edges']
            single = {}
            for e, d in ca['single'].items():
                if e not in eb:
                    single[e] = d
            for e, d in cb['single'].items():
                if e not in ea:
                    single[e] = d
            merged = dict(members=ca['members'] + cb['members'],
                          bbox=(min(ba[0], bb[0]), max(ba[1], bb[1]),
                                min(ba[2], bb[2]), max(ba[3], bb[3])),
                          edges=ea | eb, single=single, legal=True)
            union(ra, rb)
            nr = find(ra)
            comps.pop(ra, None); comps.pop(rb, None)
            comps[nr] = merged
        return sorted([sorted(c['members']) for c in comps.values()])

    members = {}
    for fi in faces:
        members[fi] = [fi]
    for (fa, fb), _w in order:
        ra, rb = find(fa), find(fb)
        if ra == rb:
            continue
        cand = members[ra] + members[rb]
        if _audit_is_legal(V, VT, F, FT, cand, zero_tol=zero_tol, area_tol=area_tol, eps=eps,
                           include_pairs=False):
            merged = members.pop(ra) + members.pop(rb)
            union(ra, rb)
            members[find(ra)] = merged
    return sorted([sorted(v) for v in members.values()])


def _signed_uv_area_pts(pts):
    """扇形三角化多边形 UV 点的 signed 面积（仅用于单面修复辅助）。"""
    a = 0.0
    for k in range(1, len(pts) - 1):
        a += float((pts[k, 0] - pts[0, 0]) * (pts[k + 1, 1] - pts[0, 1])
                   - (pts[k, 1] - pts[0, 1]) * (pts[k + 1, 0] - pts[0, 0]))
    return 0.5 * a


def make_positive_face_uv(uv, target_area=None):
    """把单个非法面的 UV 修成正面积（保持不影响其他面）：负面积在其 bbox 内镜像，退化则按 target_area 生成直角三角形。"""
    pts = np.asarray(uv, float).copy()
    s = _signed_uv_area_pts(pts)
    if abs(s) > 1e-16:
        if s < 0:
            lo, hi = float(pts[:, 0].min()), float(pts[:, 0].max())
            if hi - lo > 1e-12:
                pts[:, 0] = lo + hi - pts[:, 0]
            else:
                lo, hi = float(pts[:, 1].min()), float(pts[:, 1].max())
                if hi - lo > 1e-12:
                    pts[:, 1] = lo + hi - pts[:, 1]
            if _signed_uv_area_pts(pts) > 0:
                return pts
        else:
            return pts
    c = pts.mean(0)
    ta = float(target_area) if target_area and target_area > 0 else 1e-8
    L = max(1e-5, (2.0 * ta) ** 0.5)
    return np.array([[c[0] - L / 2, c[1] - L / 2],
                     [c[0] + L / 2, c[1] - L / 2],
                     [c[0] - L / 2, c[1] + L / 2]], float)


def partition_chart_spatial(V, VT, F, FT, faces, zero_tol=1e-12, area_tol=1e-12,
                            eps=1e-12, min_faces=1):
    """按 3D 面心 PCA 主轴中位递归二分非法 chart，直到每片通过精确审计；返回 (pieces, stats)。

    比 partition_chart_legal 的贪心并查集合并更适合 1000+ 面大 chart 的快速拆片；单面仍非法时
    原样返回（由 repair_illegal_charts 做单面正面积修复）。pieces 为面列表的列表，覆盖输入 faces 且不重。
    """
    V = np.asarray(V, float)
    F = np.asarray(F, dtype=object)
    stats = dict(nodes=0, audits=0, max_depth=0)

    def audit_legal(fs):
        stats['audits'] += 1
        return _audit_is_legal(V, VT, F, FT, fs, zero_tol=zero_tol, area_tol=area_tol,
                               eps=eps, include_pairs=False)

    def rec(fs, depth=0):
        stats['nodes'] += 1
        stats['max_depth'] = max(stats['max_depth'], depth)
        fs = [int(x) for x in fs]
        if audit_legal(fs):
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


def repair_illegal_charts(V, VT, F, FT, zero_tol=1e-12, area_tol=1e-12, eps=1e-12,
                          greedy_max_faces=256, verbose=False, return_lineage=False,
                          bad_chart_ids=None):
    """整图预修复：把所有非法 chart 变成精确合法 chart，返回 (VTn, FTn, stats)。

    - 合法 chart 原样保留（UV 坐标/形状不变）；
    - 面数 <= greedy_max_faces 的非法 chart 用 partition_chart_legal 邻接贪心合并（保留更多相邻面、少拆片）；
      更大的 chart 用 partition_chart_spatial 按 PCA 主轴递归二分（避免 O(N²) 合并卡死）；greedy_max_faces=0 强制全空间切分；
    - 单面非法（负面积/UV 退化）用 make_positive_face_uv 修复，退化目标面积按全图 UV/3D 面积尺度估计；
    - 每个最终 chart 分配独立 VT id，使下游 seam-split/xatlas 识别为独立岛。
    输入 F 需为三角面；3D 几何 V/F 不变，仅 FT/VT 变化。
    return_lineage=True 时额外返回 face_parent 列表（每个输入面所属的原始输入 chart 序号），供后续同父 chart 合并。
    bad_chart_ids 可选：调用方已用同口径 whole_atlas_audit 得出坏 chart 序号时，跳过好 chart 复审并只做
    受影响子 chart 的最终复核；传 [] 表示已知全图合法，直接原样返回（不再重复审计）。
    """
    t0 = time.time()
    F = np.asarray(F, dtype=object)
    if any(len(row) != 3 for row in F):
        raise ValueError('repair_illegal_charts requires triangulated faces')
    VT = np.asarray(VT, float)
    FTl = [[int(x) for x in row] for row in FT]
    known_bad = None if bad_chart_ids is None else set(int(x) for x in bad_chart_ids)
    nf = len(F)
    global_scale2 = None  # 仅在需要修单面时惰性计算（49k 面 np.cross/norm 汇总在 postpack 可省）

    def _get_global_scale2():
        nonlocal global_scale2
        if global_scale2 is None:
            Fi = np.asarray([[int(x) for x in F[fi]] for fi in range(nf)], dtype=np.intp)
            Ti = np.asarray(FTl, dtype=np.intp)
            a3 = 0.5 * np.linalg.norm(np.cross(V[Fi[:, 1]] - V[Fi[:, 0]],
                                               V[Fi[:, 2]] - V[Fi[:, 0]]), axis=1).sum()
            uv0 = VT[Ti[:, 0]]
            uv1 = VT[Ti[:, 1]] - uv0
            uv2 = VT[Ti[:, 2]] - uv0
            sum_uv = 0.5 * float(np.abs(uv1[:, 0] * uv2[:, 1] - uv1[:, 1] * uv2[:, 0]).sum())
            sum_3d = float(a3)
            global_scale2 = (sum_uv / sum_3d) if sum_3d > 1e-18 else 1.0
        return global_scale2

    fixed_single = 0
    groups = inj.chart_groups_from_corners(F, FTl, list(range(nf)))
    charts = []  # dict(faces=[...], fixed={fi: new_uv})
    split_info = []
    n_bad_in = 0; bad_faces_in = 0; max_parent = 0
    split_nodes = 0; split_audits = 0; max_depth = 0
    greedy_parents = 0; spatial_parents = 0
    bad_face_set = set()

    def single_fixed(fi):
        nonlocal fixed_single
        fi = int(fi)
        fixed_single += 1
        uv = VT[[int(t) for t in FTl[fi]]]
        vv = [int(x) for x in F[fi]]
        a3 = 0.5 * float(np.linalg.norm(np.cross(V[vv[1]] - V[vv[0]], V[vv[2]] - V[vv[0]])))
        return dict(faces=[fi], fixed={fi: make_positive_face_uv(
            uv, target_area=max(1e-10, a3 * _get_global_scale2()))})

    # 2026-12-18（第十轮）：先做一次向量化充分条件预检，通过者直接判合法、跳过逐 chart audit_faces
    # （不通过者仍走完整 audit_faces，判定结果与原路径逐 chart 等价）
    fast_ok = _charts_fast_legal_mask(V, VT, F, FTl, groups, zero_tol=zero_tol, area_tol=area_tol,
                                      eps=eps, check_overlaps=True)
    for gi, faces in enumerate(groups):
        if known_bad is not None and gi not in known_bad:
            charts.append(dict(faces=list(faces), fixed={}, parent=gi))
            continue
        if fast_ok[gi]:
            charts.append(dict(faces=list(faces), fixed={}, parent=gi))
            continue
        if _audit_is_legal(V, VT, F, FTl, faces, zero_tol=zero_tol, area_tol=area_tol,
                           eps=eps, include_pairs=False):
            charts.append(dict(faces=list(faces), fixed={}, parent=gi))
            continue
        n_bad_in += 1; bad_faces_in += len(faces); max_parent = max(max_parent, len(faces))
        bad_face_set.update(int(f) for f in faces)
        start_idx = len(charts)
        if len(faces) <= 1:
            pieces = [list(faces)]
        elif len(faces) <= int(greedy_max_faces):
            pieces = partition_chart_legal(V, VT, F, FTl, faces, zero_tol=zero_tol,
                                           area_tol=area_tol, eps=eps)
            greedy_parents += 1
        else:
            pieces, st = partition_chart_spatial(V, VT, F, FTl, faces, zero_tol=zero_tol,
                                                 area_tol=area_tol, eps=eps)
            spatial_parents += 1
            split_nodes += st['nodes']; split_audits += st['audits']
            max_depth = max(max_depth, st['max_depth'])
        nsub = 0
        for pc in pieces:
            if len(pc) > 1:
                # 贪心快路径/空间切分只在精确 audit_faces 合法时才产出多面子 chart，无需重复审计
                charts.append(dict(faces=list(pc), fixed={})); nsub += 1
                continue
            fi = int(pc[0])
            if _audit_is_legal(V, VT, F, FTl, [fi], zero_tol=zero_tol, area_tol=area_tol,
                               eps=eps, include_pairs=False):
                charts.append(dict(faces=[fi], fixed={}))
            else:
                charts.append(single_fixed(fi))
            nsub += 1
        for ch in charts[start_idx:]:
            ch['parent'] = gi
        split_info.append(dict(parent=gi, nfaces=len(faces), nsub=nsub))

    face_parent = [-1] * nf
    if return_lineage:
        for ch in charts:
            for fi in ch['faces']:
                face_parent[int(fi)] = int(ch['parent'])
    if n_bad_in == 0:
        # 已知/审计确认全图合法：无需重排 VT/FT 再做二次全量复审
        VTn = VT.copy()
        FTn = np.array([[int(x) for x in row] for row in FTl], dtype=object)
        stats = dict(charts_in=len(groups), bad_in=0, bad_faces_in=0,
                     max_bad_parent_faces=0, charts_out=len(charts),
                     actual_charts=len(charts), bad_out=0, subcharts=0,
                     split_nodes=0, split_audits=0, max_depth=0,
                     greedy_parents=0, spatial_parents=0,
                     greedy_max_faces=int(greedy_max_faces),
                     fixed_single_faces=0, elapsed_s=round(time.time() - t0, 2),
                     split=[])
        if verbose:
            print('repair_illegal_charts:', stats, flush=True)
        if return_lineage:
            return VTn, FTn, stats, face_parent
        return VTn, FTn, stats
    # 只分配被 FTnew 引用的新 VT，避免保留整份未引用的旧 VT 导致 OBJ 体积翻倍
    VTnew = []
    FTnew = [[int(x) for x in row] for row in FTl]
    for ch in charts:
        mp = {}
        for fi in ch['faces']:
            row = []
            fixed_uv = ch['fixed'].get(int(fi))
            for k, t in enumerate(FTl[int(fi)]):
                old = int(t)
                key = ('fixed', int(fi), k) if fixed_uv is not None else old
                if key not in mp:
                    mp[key] = len(VTnew)
                    if fixed_uv is not None:
                        VTnew.append(np.asarray(fixed_uv[k], float))
                    else:
                        VTnew.append(VT[old].copy())
                row.append(mp[key])
            FTnew[int(fi)] = row
    VTn = np.asarray(VTnew, float)
    FTn = np.array(FTnew, dtype=object)
    # 只需在受影响面集合内重新分组：重建后每个子 chart 拥有独立 VT，不可能与好 chart 重新连片
    groups2 = inj.chart_groups_from_corners(F, FTn, sorted(bad_face_set))
    bad = 0
    for faces in groups2:
        if not _audit_is_legal(V, VTn, F, FTn, faces, zero_tol=zero_tol, area_tol=area_tol,
                               eps=eps, include_pairs=False):
            bad += 1
    stats = dict(charts_in=len(groups), bad_in=n_bad_in, bad_faces_in=bad_faces_in,
                 max_bad_parent_faces=max_parent, charts_out=len(charts),
                 actual_charts=len(groups2), bad_out=bad, subcharts=sum(x['nsub'] for x in split_info),
                 split_nodes=split_nodes, split_audits=split_audits, max_depth=max_depth,
                 greedy_parents=greedy_parents, spatial_parents=spatial_parents,
                 greedy_max_faces=int(greedy_max_faces),
                 fixed_single_faces=fixed_single, elapsed_s=round(time.time() - t0, 2),
                 split=split_info)
    if verbose:
        print('repair_illegal_charts:', {k: v for k, v in stats.items() if k != 'split'}, flush=True)
    if return_lineage:
        return VTn, FTn, stats, face_parent
    return VTn, FTn, stats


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
    """把总 signed UV 面积为负的整 chart 在其 bbox 内镜像回正；返回 (VT2, mirrored_chart_ids)。

    2026-12-19（第十一轮）：等长三角/多边形行时用一次向量扇区展开 + np.bincount 求每 chart 的
    signed 面积（6,315 chart 0.60s → ~0.1s），求和顺序与逐 chart 累加一致；|面积| ≤ 1e-9 的
    临界 chart 回退逐 chart 精确累加，判定阈值仍为 `< 0.0` 不变。
    """
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    signed = None
    try:
        Fa = np.asarray(F, dtype=np.int64)
        Ta = np.asarray(FT, dtype=np.int64)
        if (Fa.ndim == 2 and Ta.shape == Fa.shape and Fa.shape[0] == len(F) and Fa.shape[1] >= 3):
            m = Ta.shape[1]
            flat_faces = []; flat_gi = []
            for ci, faces in enumerate(groups):
                for fi in faces:
                    flat_faces.append(int(fi)); flat_gi.append(ci)
            if flat_faces and len(groups):
                ff = np.asarray(flat_faces, np.int64)
                gi_arr = np.asarray(flat_gi, np.int64)
                Ta_s = Ta[ff]
                nfan = m - 2
                kk = np.arange(1, m - 1, dtype=np.int64)
                fidx = np.repeat(np.arange(len(ff), dtype=np.int64), nfan)
                kv = np.tile(kk, len(ff))
                VTf = np.asarray(VT2, float)
                p0 = VTf[Ta_s[fidx, 0]]; p1 = VTf[Ta_s[fidx, kv]]; p2 = VTf[Ta_s[fidx, kv + 1]]
                a2 = ((p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1])
                      - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0]))
                signed = 0.5 * np.bincount(gi_arr[fidx], weights=a2, minlength=len(groups))
    except Exception:
        signed = None
    mirrored = []
    for ci, faces in enumerate(groups):
        if signed is not None:
            sa = float(signed[ci])
            if abs(sa) <= 1e-9:
                sa = _chart_signed_uv_area(VT2, F, FT, faces)
        else:
            sa = _chart_signed_uv_area(VT2, F, FT, faces)
        if sa < 0.0:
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


def _tri_arrays(VT, F, FT, groups):
    """把 chart 面扇区三角化成 (A float64 (n,3,2), gi int64, face int64) 批量数组。

    与 _tri_records 同判据（UV 面积 > 2e-12 的扇区保留），但用一次批量花式索引代替逐三角
    np.array 构建：5 万面从 ~1.0s 降到 ~0.2s，且不必建 5 万个 dict。
    2026-12-19（第十一轮）：等长整型行（三角/四边网格）再走 numpy repeat/tile 扇区展开快路径
    （49k 面 73ms → ~15–20ms），输出顺序/内容与逐面 append 旧路径逐元素一致；不等长行回退旧循环。
    """
    try:
        Fa = np.asarray(F, dtype=np.int64)
        Ta = np.asarray(FT, dtype=np.int64)
        uniform = (Fa.ndim == 2 and Ta.shape == Fa.shape and Fa.shape[0] == len(F) and Fa.shape[1] >= 3)
    except Exception:
        uniform = False
    if uniform:
        m = Ta.shape[1]
        flat_faces = []; flat_gi = []
        for ci, faces in enumerate(groups):
            for fi in faces:
                flat_faces.append(int(fi)); flat_gi.append(ci)
        if not flat_faces:
            return np.zeros((0, 3, 2)), np.zeros(0, np.int64), np.zeros(0, np.int64)
        ff = np.asarray(flat_faces, np.int64)
        gi_arr = np.asarray(flat_gi, np.int64)
        Ta_s = Ta[ff]
        nfan = m - 2
        kk = np.arange(1, m - 1, dtype=np.int64)
        fidx = np.repeat(np.arange(len(ff), dtype=np.int64), nfan)
        kv = np.tile(kk, len(ff))
        idx = np.stack([Ta_s[fidx, 0], Ta_s[fidx, kv], Ta_s[fidx, kv + 1]], 1)
        A = np.asarray(VT, float)[idx]
        a2 = ((A[:, 1, 0] - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1])
              - (A[:, 1, 1] - A[:, 0, 1]) * (A[:, 2, 0] - A[:, 0, 0]))
        keep = np.abs(a2) > 2e-12
        return A[keep], gi_arr[fidx][keep], ff[fidx][keep]
    v0 = []; v1 = []; v2 = []; gi = []; fa = []
    for ci, faces in enumerate(groups):
        for fi in faces:
            fi = int(fi)
            ft = [int(t) for t in FT[fi]]
            for k in range(1, len(ft) - 1):
                v0.append(ft[0]); v1.append(ft[k]); v2.append(ft[k + 1])
                gi.append(ci); fa.append(fi)
    if not v0:
        return np.zeros((0, 3, 2)), np.zeros(0, np.int64), np.zeros(0, np.int64)
    idx = np.stack([np.asarray(v0, np.int64), np.asarray(v1, np.int64), np.asarray(v2, np.int64)], 1)
    A = np.asarray(VT, float)[idx]
    a2 = ((A[:, 1, 0] - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1])
          - (A[:, 1, 1] - A[:, 0, 1]) * (A[:, 2, 0] - A[:, 0, 0]))
    keep = np.abs(a2) > 2e-12
    return A[keep], np.asarray(gi, np.int64)[keep], np.asarray(fa, np.int64)[keep]


def find_cross_chart_overlaps(VT, F, FT, groups=None, area_tol=1e-12, eps=1e-12, max_pairs=200000):
    """全图精确重叠中只保留跨 chart 对；返回 list[(chart_a,chart_b,area)]。"""
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    A, gi, _fa = _tri_arrays(VT, F, FT, groups)
    pairs, _area, _by = inj.find_overlaps_arrays(A, area_tol=area_tol, eps=eps, max_pairs=max_pairs,
                                                   gi=gi, pair_mode='cross')
    out = []
    for a, b, ar in pairs:
        ga, gb = int(gi[a]), int(gi[b])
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
    """两 chart 三角集的正面积重叠计数与面积和。

    2026-12-19（第十一轮）：先堆成 (n,3,2) 数组做向量 AABB + 自高度 SAT 剪枝，只对存活对调用
    tri_positive_overlap（面积阈值/eps 判据与逐对旧循环完全一致；不等长/异常输入回退旧循环）。
    """
    na, nb = len(ta), len(tb)
    if na == 0 or nb == 0:
        return 0, 0.0
    try:
        A = np.asarray(ta, float); B = np.asarray(tb, float)
        ok_shape = (A.shape == (na, 3, 2) and B.shape == (nb, 3, 2))
    except Exception:
        ok_shape = False
    if not ok_shape:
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
    AB = np.concatenate([A, B], 0)
    ax0 = A[:, :, 0].min(1); ax1 = A[:, :, 0].max(1); ay0 = A[:, :, 1].min(1); ay1 = A[:, :, 1].max(1)
    bx0 = B[:, :, 0].min(1); bx1 = B[:, :, 0].max(1); by0 = B[:, :, 1].min(1); by1 = B[:, :, 1].max(1)
    m = ~((ax1[:, None] < bx0[None, :] - eps) | (bx1[None, :] < ax0[:, None] - eps)
          | (ay1[:, None] < by0[None, :] - eps) | (by1[None, :] < ay0[:, None] - eps))
    ia, ib = np.nonzero(m)
    if len(ia) == 0:
        return 0, 0.0
    s2 = ((AB[:, 1, 0] - AB[:, 0, 0]) * (AB[:, 2, 1] - AB[:, 0, 1])
          - (AB[:, 1, 1] - AB[:, 0, 1]) * (AB[:, 2, 0] - AB[:, 0, 0]))
    ii = ia.astype(np.int64); jj = ib.astype(np.int64) + na
    keep = (np.abs(s2[ii]) > 2.0 * area_tol) & (np.abs(s2[jj]) > 2.0 * area_tol)
    ii = ii[keep]; jj = jj[keep]
    if len(ii):
        ii, jj = inj._sat_shrink_pairs(AB, ii, jj, s2, eps=eps)
    n = 0; s = 0.0
    for a, b in zip(ii.tolist(), jj.tolist()):
        ok, ar = inj.tri_positive_overlap(A[a].ravel().tolist(), B[b - na].ravel().tolist(),
                                         eps=eps, area_tol=area_tol)
        if ok:
            n += 1; s += ar
    return n, s


def _scale_chart(VT, faces, F, FT, factor):
    tids = sorted({int(t) for fi in faces for t in FT[int(fi)]})
    if not tids:
        return
    p = VT[tids]; cen = p.mean(0)
    VT[tids] = (p - cen) * factor + cen


def _chart_uv_ids(F, FT, faces):
    return sorted({int(t) for fi in faces for t in FT[int(fi)]})


def _chart_bbox_from_ids(VT, ids):
    p = VT[ids]
    return p.min(0), p.max(0)


def _chart_uv_area(VT, F, FT, group):
    """chart 在 UV 空间的面积（扇形分解，支持三角形/四边形）。"""
    tot = 0.0
    for fi in group:
        ids = [int(t) for t in FT[int(fi)]]
        if len(ids) < 3:
            continue
        p = VT[ids]
        a = 0.0
        for k in range(1, len(ids) - 1):
            d1 = p[k] - p[0]
            d2 = p[k + 1] - p[0]
            a += float(d1[0] * d2[1] - d1[1] * d2[0])
        tot += 0.5 * abs(a)
    return tot


class _ChartBBoxGrid:
    """chart 级 bbox 均匀网格：把「候选位置是否与任何 chart 相交」从 O(#charts) 降到 O(局部)。

    6000+ chart 时每次候选校验都要遍历全部 chart 的 bbox（每候选 ~1ms），而 relocate 每个
    碰撞 chart 往往要试 5–10 个候选位，这里是纯开销。网格只按 chart bbox 落桶，桶内仍是
    bbox + 精确三角校验，判据与全量遍历完全一致（不分桶漏判：桶覆盖整个 [0,1]²）。
    """

    def __init__(self, bboxes, res=64):
        self.res = int(res)
        self.cells = {}
        for ci, (lo, hi) in enumerate(bboxes):
            for key in self._span(lo, hi):
                self.cells.setdefault(key, []).append(ci)

    def _span(self, lo, hi):
        r = self.res
        ix0 = max(0, min(r - 1, int(lo[0] * r)))
        ix1 = max(0, min(r - 1, int(hi[0] * r)))
        iy0 = max(0, min(r - 1, int(lo[1] * r)))
        iy1 = max(0, min(r - 1, int(hi[1] * r)))
        for iy in range(iy0, iy1 + 1):
            base = iy * r
            for ix in range(ix0, ix1 + 1):
                yield base + ix

    def update(self, ci, lo, hi):
        for key in self._span(lo, hi):
            lst = self.cells.setdefault(key, [])
            if ci not in lst:
                lst.append(ci)

    def candidates(self, lo, hi):
        out = set()
        for key in self._span(lo, hi):
            lst = self.cells.get(key)
            if lst:
                out.update(lst)
        return out


def _chart_collides_all(VT, tgt, groups, bboxes, F, FT, area_tol=1e-12, eps=1e-12,
                        grid=None):
    """精确检查 target chart 是否与任意其它 chart 有正面积 UV 相交（bbox 预筛）。"""
    tlo, thi = bboxes[tgt]
    cand = grid.candidates(tlo, thi) if grid is not None else range(len(groups))
    ta = _chart_tris(VT, F, FT, groups[tgt])
    for oc in cand:
        if oc == tgt:
            continue
        olo, ohi = bboxes[oc]
        if (ohi[0] < tlo[0] - eps or olo[0] > thi[0] + eps
                or ohi[1] < tlo[1] - eps or olo[1] > thi[1] + eps):
            continue
        tb = _chart_tris(VT, F, FT, groups[oc])
        n, _s = _pair_overlap(ta, tb, area_tol=area_tol, eps=eps)
        if n:
            return True
    return False


def _raster_occupancy(VT, F, FT, exclude_faces, grid_res):
    """栅格化除 exclude_faces 外所有三角面到 grid_res² 占位图（返回 0/1 uint8；失败返回 None）。"""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    R = int(grid_res); P = R - 1
    img = Image.new('L', (R, R), 0); dr = ImageDraw.Draw(img)
    exclude = set(int(x) for x in exclude_faces)
    for fi in range(len(F)):
        if fi in exclude:
            continue
        pts = [(float(VT[int(t)][0]) * P, float(VT[int(t)][1]) * P) for t in FT[fi]]
        if len(pts) >= 3:
            dr.polygon(pts, fill=1)
    return np.asarray(img, dtype=np.uint8)


def _chart_template(VT, F, FT, faces, grid_res, ids=None, vt_lists=None):
    """把单个 chart 栅格成局部二值模板，返回 (mask uint8, base_x, base_y) 或 None。

    模板坐标与 _free_shifts_from_template 的候选列/行约定一致：把 mask 左上角放在整数像素
    (col,row) 时，对应的 UV 平移为 ((col-base_x)/P, (row-base_y)/P)。
    ids：可选的预计算 UV id 列表（_ChartOccupancyIndex 缓存复用，省掉每个 chart 重复构造集合）。
    vt_lists：可选 (u_list, v_list) = (VT[:,0].tolist(), VT[:,1].tolist())；批量栅格化时复用，
    避免逐角点做 numpy 标量索引（常服-v2 5 万面 15 万角点，省 ~0.1s/次；逐位结果不变）。
    """
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    R = int(grid_res); P = R - 1
    if ids is None:
        ids = _chart_uv_ids(F, FT, faces)
    if not ids:
        return None
    p = VT[ids]; mn = p.min(0); mx = p.max(0)
    bw = int(np.ceil((mx[0] - mn[0]) * P)) + 1
    bh = int(np.ceil((mx[1] - mn[1]) * P)) + 1
    margin = 4
    canvas_w = max(1, min(R, bw + 2 * margin)); canvas_h = max(1, min(R, bh + 2 * margin))
    if vt_lists is not None:
        ul, vl = vt_lists
        m0 = float(mn[0]); m1 = float(mn[1]); Pf = float(P); mf = float(margin)
    tm_img = Image.new('L', (canvas_w, canvas_h), 0); td = ImageDraw.Draw(tm_img)
    for fi in faces:
        if vt_lists is not None:
            pts = [((ul[int(t)] - m0) * Pf + mf, (vl[int(t)] - m1) * Pf + mf) for t in FT[int(fi)]]
        else:
            pts = [(float((VT[int(t)][0] - mn[0]) * P) + margin,
                    float((VT[int(t)][1] - mn[1]) * P) + margin) for t in FT[int(fi)]]
        if len(pts) >= 3:
            td.polygon(pts, fill=1)
    tm = np.asarray(tm_img, dtype=np.uint8)
    ys, xs = np.nonzero(tm)
    if len(ys) == 0:
        # 亚像素极小 UV 面在栅格上没落点：退化为 bbox 中心 1×1 模板
        cy = int(round(float(np.mean((VT[ids][:, 1] - mn[1]) * P)))) + margin
        cx = int(round(float(np.mean((VT[ids][:, 0] - mn[0]) * P)))) + margin
        y0 = min(max(cy, 0), canvas_h - 1); x0 = min(max(cx, 0), canvas_w - 1)
        tmc = np.ones((1, 1), np.uint8)
    else:
        y0, x0 = int(ys.min()), int(xs.min())
        tmc = tm[y0:int(ys.max()) + 1, x0:int(xs.max()) + 1].copy()
    th, tw = tmc.shape
    if th > R or tw > R:
        return None
    base_x = float(mn[0] * P + x0 - margin)
    base_y = float(mn[1] * P + y0 - margin)
    return tmc, base_x, base_y


def _dilate_occ(occ, pad_px):
    """占据图按 pad_px 膨胀（优先 cv2，回退 scipy binary_dilation；边界语义一致按 0 填充）。"""
    u8 = np.asarray(occ, dtype=np.uint8)
    if pad_px <= 0:
        return u8
    try:
        import cv2
        k = np.ones((2 * pad_px + 1, 2 * pad_px + 1), np.uint8)
        return cv2.dilate(u8, k, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    except Exception:
        from scipy.ndimage import binary_dilation
        return binary_dilation(u8.astype(bool), structure=np.ones((2 * pad_px + 1, 2 * pad_px + 1), dtype=bool)).astype(np.uint8)


def _topk_free_positions(free, pref_x, pref_y, top_k=8):
    """按到 (pref_x,pref_y) 的欧氏距离取 free 布尔图中最近的 top_k 个 True 像素。

    从偏好点向外扩窗；一旦已找到 >=top_k 个点且第 k 近距离 <= 窗口半径，窗外任意点
    Chebyshev 距离 > 半径 ⇒ 欧氏距离更远，结果与全图排序等价，避免对百万级空闲点全量算距离。
    """
    import math
    H, W = free.shape
    if H == 0 or W == 0:
        return None
    px = float(pref_x); py = float(pref_y)
    r = 16.0
    max_r = float(max(H, W)) + max(abs(px), abs(py), abs(px - W), abs(py - H)) + 4.0
    while True:
        ix0 = max(0, int(math.floor(px - r)))
        ix1 = min(W, int(math.ceil(px + r)) + 1)
        iy0 = max(0, int(math.floor(py - r)))
        iy1 = min(H, int(math.ceil(py + r)) + 1)
        sub = free[iy0:iy1, ix0:ix1]
        ys, xs = np.nonzero(sub)
        n = len(xs)
        full = (ix0 == 0 and iy0 == 0 and ix1 == W and iy1 == H)
        if n >= top_k:
            fx = xs.astype(np.float32) + np.float32(ix0)
            fy = ys.astype(np.float32) + np.float32(iy0)
            d2 = (fx - np.float32(px)) ** 2 + (fy - np.float32(py)) ** 2
            kth = int(np.argpartition(d2, top_k - 1)[top_k - 1])
            kth_d = float(math.sqrt(float(d2[kth])))
            if full or kth_d <= r:
                order = np.argpartition(d2, top_k - 1)[:top_k]
                order = order[np.argsort(d2[order])]
                return fx[order], fy[order]
            r = min(max_r, max(r * 2.0, math.ceil(kth_d)))
        elif n > 0 and full:
            fx = xs.astype(np.float32) + np.float32(ix0)
            fy = ys.astype(np.float32) + np.float32(iy0)
            d2 = (fx - np.float32(px)) ** 2 + (fy - np.float32(py)) ** 2
            order = np.argsort(d2)
            return fx[order], fy[order]
        else:
            if full:
                return None
            r = min(max_r, r * 2.0)


def _free_shifts_from_template(tpl, occ, grid_res, pad_px=2, top_k=8):
    """给定 chart 模板与已排除自身的占据图，返回保持形状的空闲平移（按离原位由近到远）。"""
    if tpl is None or occ is None:
        return []
    R = int(grid_res); P = R - 1
    tmc, base_x, base_y = tpl[0], tpl[1], tpl[2]
    th, tw = tmc.shape
    if th > R or tw > R:
        return []
    dilated = _dilate_occ(occ, pad_px)
    if dilated.all():
        return []
    try:
        import cv2
        # TM_CCORR：输出 (R-th+1, R-tw+1)，值为模板覆盖区域的占据和；<0.5 即完全落在空闲区
        conv = np.asarray(cv2.matchTemplate(dilated, tmc, cv2.TM_CCORR), dtype=np.float32)
    except Exception:
        from scipy.signal import fftconvolve
        conv = fftconvolve(dilated.astype(np.float32), tmc[::-1, ::-1].astype(np.float32), mode='valid')
    free = conv < 0.5
    res = _topk_free_positions(free, base_x, base_y, top_k=top_k)
    if res is None:
        return []
    fx, fy = res
    out = []
    for k in range(len(fx)):
        col = float(fx[k]); row = float(fy[k])
        du = (col - base_x) / P
        dv = (row - base_y) / P
        if abs(du) < 1e-12 and abs(dv) < 1e-12:
            continue
        out.append((du, dv))
    return out


def _find_free_shifts(VT, F, FT, faces, occ, grid_res, pad_px=2, top_k=8):
    """兼容入口：现场栅格化 chart 模板后调用 _free_shifts_from_template。"""
    return _free_shifts_from_template(
        _chart_template(VT, F, FT, faces, grid_res), occ, grid_res, pad_px=pad_px, top_k=top_k)


def _free_shifts_crop(tpl, occ_crop, grid_res, pad_px, top_k, origin, box):
    """局部窗口版空闲搜索：occ_crop 是全图占据图从 origin=(ox,oy) 起的裁剪，box 限定候选左上角。

    与 _free_shifts_from_template 的判据完全一致（同一膨胀、同一 TM_CCORR<0.5），只是把卷积限制
    在一块裁剪上：cv2 的 TM_CCORR 走 DFT，成本 ∝ 搜索图面积而与模板大小无关（实测 1024² 恒 ~7–9ms，
    512² ~1.8ms，129² ~0.12ms），所以按“离原位远近”分档裁剪能把绝大多数搜索压到 0.5ms 以内。
    """
    if tpl is None or occ_crop is None:
        return []
    import math
    R = int(grid_res); P = R - 1
    tmc, base_x, base_y = tpl[0], tpl[1], tpl[2]
    th, tw = tmc.shape
    if th > R or tw > R or occ_crop.size == 0:
        return []
    ox, oy = int(origin[0]), int(origin[1])
    x0, y0, x1, y1 = [int(v) for v in box]
    if x1 < x0 or y1 < y0:
        return []
    dil = _dilate_occ(occ_crop, int(pad_px))
    if dil.all():
        return []
    try:
        import cv2
        conv = np.asarray(cv2.matchTemplate(dil, tmc, cv2.TM_CCORR), dtype=np.float32)
    except Exception:
        from scipy.signal import fftconvolve
        conv = fftconvolve(dil.astype(np.float32), tmc[::-1, ::-1].astype(np.float32), mode='valid')
    free = conv < 0.5
    r0 = max(0, y0 - oy); r1 = min(free.shape[0], y1 - oy + 1)
    c0 = max(0, x0 - ox); c1 = min(free.shape[1], x1 - ox + 1)
    if r1 <= r0 or c1 <= c0:
        return []
    sub = free[r0:r1, c0:c1]
    res = _topk_free_positions(sub, float(base_x - ox) - c0, float(base_y - oy) - r0, top_k=top_k)
    if res is None:
        return []
    fx, fy = res
    out = []
    for k in range(len(fx)):
        col = float(fx[k]) + c0 + ox
        row = float(fy[k]) + r0 + oy
        du = (col - base_x) / P
        dv = (row - base_y) / P
        if abs(du) < 1e-12 and abs(dv) < 1e-12:
            continue
        out.append((du, dv))
    return out


def _search_box(tpl, grid_res, window, pad_px):
    """返回 (box, origin)：box 为候选左上角范围（全图坐标），origin 为占据图裁剪起点（含 pad 余量）。"""
    th, tw = tpl[0].shape
    R = int(grid_res)
    bx, by = int(round(tpl[1])), int(round(tpl[2]))
    w = max(0, int(window))
    x0 = max(0, bx - w); x1 = min(R - tw, bx + w)
    y0 = max(0, by - w); y1 = min(R - th, by + w)
    if x1 < x0 or y1 < y0:
        return None, None
    pad = max(0, int(pad_px))
    ox = max(0, x0 - pad); oy = max(0, y0 - pad)
    ex = min(R, x1 + tw + pad); ey = min(R, y1 + th + pad)
    return (x0, y0, x1, y1), (ox, oy, ex, ey)


def _free_shifts_auto(occ_idx, tgt, grid_res, pad_px=2, top_k=8, windows=(64, 256), stats=None):
    """逐档窗口搜索：近窗（便宜）→扩档→全图回退，返回按距离排序的空闲位移。

    近窗命中时结果与全图搜索相同（全图取的就是最近空闲位置，最近位置若在窗内两者一致），
    只有“最近空位比窗口还远”时才需要扩档；全图仅作为最后兜底。
    """
    tpl = occ_idx.templates[tgt]
    if tpl is None:
        return []
    for w in windows:
        box, origin = _search_box(tpl, grid_res, w, pad_px)
        if box is None:
            continue
        occ = occ_idx.occupied_crop_excluding(tgt, origin[0], origin[1], origin[2], origin[3])
        shifts = _free_shifts_crop(tpl, occ, grid_res, pad_px=pad_px, top_k=top_k,
                                   origin=(origin[0], origin[1]), box=box)
        if shifts:
            if stats is not None:
                key = 'win_%d' % int(w)
                stats[key] = int(stats.get(key, 0)) + 1
            return shifts
    if stats is not None:
        stats['win_full'] = int(stats.get('win_full', 0)) + 1
    return _free_shifts_from_template(tpl, occ_idx.occupied_excluding(tgt), grid_res,
                                      pad_px=pad_px, top_k=top_k)


class _ChartOccupancyIndex:
    """relocate 专用增量占据图：一次栅格化全部 chart 模板，按 chart 维护锚点与计数。

    避免每个碰撞对都重画全部 5 万面 + 整张 2048² FFT：排除目标 chart 只需在计数图上做局部减法，
    平移成功后同步更新目标 patch；缩放后才重建该 chart 模板。
    """

    def __init__(self, VT, F, FT, groups, grid_res, cached_templates=None, chart_ids=None):
        """cached_templates：可选，形如 export_templates() 的 [None|(mask, off_x, off_y)]。
        同档收尾 pass 的几何只做过整像素平移（形状不变），复用上一 pass 的 mask、按当前 bbox
        重算锚点即可，省掉逐 chart PIL 栅格化（~0.38s/次）。
        chart_ids：可选，调用方已算好的每 chart UV id 列表（relocate 入口已为 bbox 算过一份），
        直接复用避免每次构造索引再算一遍（6315 chart ~0.04s/次）。"""
        self.R = int(grid_res); self.P = self.R - 1
        self.F = F; self.FT = FT; self.groups = groups
        self.templates = []; self.anchors = []
        self.counts = np.zeros((self.R, self.R), dtype=np.uint16)
        self.available = True
        VT = np.asarray(VT, float)
        # 2026-12-19（第十一轮）：每 chart 的 UV id 只算一次并缓存；构造模板 / export_templates / rebuild
        # 都复用它（F/FT 不变则 id 集合不变；FT 变化时调用方会重建整个索引）。
        if chart_ids is not None and len(chart_ids) == len(groups):
            self.ids = chart_ids
        else:
            self.ids = [_chart_uv_ids(F, FT, faces) for faces in groups]
        vt_lists = (VT[:, 0].tolist(), VT[:, 1].tolist()) if (cached_templates is None) else None
        for ci, faces in enumerate(groups):
            ids = self.ids[ci]
            if cached_templates is not None:
                ce = cached_templates[ci] if ci < len(cached_templates) else None
                if ce is not None:
                    mask, off_x, off_y = ce
                    if len(ids):
                        mn = VT[ids].min(0)
                        tpl = (mask, float(mn[0] * self.P + off_x), float(mn[1] * self.P + off_y))
                    else:
                        tpl = None
                else:
                    tpl = _chart_template(VT, F, FT, faces, self.R, ids=ids, vt_lists=None)
            else:
                tpl = _chart_template(VT, F, FT, faces, self.R, ids=ids, vt_lists=vt_lists)
            self.templates.append(tpl)
            if tpl is None:
                self.anchors.append((0, 0)); self.available = False; continue
            mask, bx, by = tpl
            ix, iy = int(round(bx)), int(round(by))
            self.anchors.append((ix, iy))
            self._stamp(ix, iy, mask, +1)

    def export_templates(self, VT):
        """导出 [(mask, off_x, off_y)]：anchor = mn(VT[ids]) * P + off_x/off_y，供同形状后续 pass 复用。"""
        VT = np.asarray(VT, float); out = []
        for ci, tpl in enumerate(self.templates):
            if tpl is None:
                out.append(None); continue
            ids = self.ids[ci] if ci < len(self.ids) else _chart_uv_ids(self.F, self.FT, self.groups[ci])
            mn = VT[ids].min(0) if len(ids) else np.zeros(2)
            out.append((tpl[0], float(tpl[1] - mn[0] * self.P), float(tpl[2] - mn[1] * self.P)))
        return out

    def _clip(self, ix, iy, mask):
        th, tw = mask.shape
        x0 = max(0, ix); y0 = max(0, iy)
        x1 = min(self.R, ix + tw); y1 = min(self.R, iy + th)
        if x1 <= x0 or y1 <= y0:
            return None
        return x0, y0, x1, y1, mask[y0 - iy:y1 - iy, x0 - ix:x1 - ix]

    def _stamp(self, ix, iy, mask, sign):
        c = self._clip(ix, iy, mask)
        if c is None:
            return
        x0, y0, x1, y1, m = c
        patch = self.counts[y0:y1, x0:x1]
        if sign > 0:
            patch += m
        else:
            patch -= m

    def occupied_excluding(self, tgt):
        occ = (self.counts > 0).astype(np.uint8)
        tpl = self.templates[tgt]
        if tpl is not None:
            mask = tpl[0]
            ix, iy = self.anchors[tgt]
            c = self._clip(ix, iy, mask)
            if c is not None:
                x0, y0, x1, y1, m = c
                occ[y0:y1, x0:x1] = (self.counts[y0:y1, x0:x1].astype(np.int32) - m > 0).astype(np.uint8)
        return occ

    def occupied_crop_excluding(self, tgt, x0, y0, x1, y1):
        """返回 counts 在 [x0:x1, y0:y1] 的二值裁剪，并在裁剪内扣除目标自身（等价全图版，代价 ∝ 裁剪面积）。"""
        sub = self.counts[max(0, int(y0)):max(0, int(y1)), max(0, int(x0)):max(0, int(x1))]
        if sub.size == 0:
            return np.zeros((0, 0), np.uint8)
        occ = (sub > 0).astype(np.uint8)
        tpl = self.templates[tgt]
        if tpl is None:
            return occ
        mask = tpl[0]
        ix, iy = self.anchors[tgt]
        c = self._clip(ix, iy, mask)
        if c is None:
            return occ
        cx0, cy0, cx1, cy1, m = c
        ax0 = max(cx0, int(x0)); ay0 = max(cy0, int(y0))
        ax1 = min(cx1, int(x1)); ay1 = min(cy1, int(y1))
        if ax1 <= ax0 or ay1 <= ay0:
            return occ
        sm = m[ay0 - cy0: ay1 - cy0, ax0 - cx0: ax1 - cx0]
        part = sub[ay0 - max(0, int(y0)): ay1 - max(0, int(y0)),
                   ax0 - max(0, int(x0)): ax1 - max(0, int(x0))].astype(np.int32) - sm
        occ[ay0 - max(0, int(y0)): ay1 - max(0, int(y0)),
            ax0 - max(0, int(x0)): ax1 - max(0, int(x0))] = (part > 0).astype(np.uint8)
        return occ

    def set_anchor(self, cid, ix, iy):
        tpl = self.templates[cid]
        if tpl is None:
            self.anchors[cid] = (ix, iy)
            return
        ox, oy = self.anchors[cid]
        if (ox, oy) == (ix, iy):
            return
        self._stamp(ox, oy, tpl[0], -1)
        self._stamp(ix, iy, tpl[0], +1)
        self.anchors[cid] = (ix, iy)

    def rebuild(self, cid, VT, F, FT, groups):
        old = self.templates[cid]
        if old is not None:
            ox, oy = self.anchors[cid]
            self._stamp(ox, oy, old[0], -1)
        ids = self.ids[cid] if cid < len(self.ids) else None
        tpl = _chart_template(VT, F, FT, groups[cid], self.R, ids=ids)
        self.templates[cid] = tpl
        if tpl is None:
            self.anchors[cid] = (0, 0); self.available = False; return
        mask, bx, by = tpl
        ix, iy = int(round(bx)), int(round(by))
        self.anchors[cid] = (ix, iy)
        self._stamp(ix, iy, mask, +1)


def relocate_cross_uv_overlaps(V, VT, F, FT, groups=None, grid_res=2048, pad_px=2,
                               search_factors=(0.999, 0.99, 0.97, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.6, 0.5, 0.4, 0.3),
                               max_iters=30, search_resolution=1024, allow_shrink=True,
                               shrink_area_limit=None, search_windows=(64, 256),
                               carry_pairs=True, containment_frac=0.6, search_topk=8,
                               stats=None, template_cache=None, out_template_cache=None):
    """优先平移碰撞 chart 到空闲区域（保持尺寸/形状/畸变不变），放不下才最小缩放。

    返回 (VT2, fixes)；fixes 每条含 action='relocate'（带 delta）或 'shrink' / 'both'。
    search_resolution 仅限制平移候选栅格化的分辨率（默认上限 1024，省掉 2048 全图模板匹配的
    4×像素开销）；命中候选仍用全精度精确三角碰撞校验，最终合法性由 whole_atlas_audit 把关。
    传 None 可关闭降采样搜索、严格使用 grid_res。
    allow_shrink=False 时只做无损平移：放不下的碰撞对保留到 fixes 里 action='unresolved'
    （不改几何），供调用方决定是否整图等比缩放后重试，避免个别 chart 被单独缩退出密度不一致。
    shrink_area_limit（单位：grid_res 下的 texel²）限制“局部缩放”只对小块 chart 生效：
    超过该面积的 chart 即使 allow_shrink=True 也记为 unresolved，交由调用方整图等比缩放处理，
    避免紧排布局下把 100+ 面的 chart 单独缩到 0.3 破坏纹素密度一致性。

    2026-12-18（第八轮）：
    * search_windows：空闲搜索按“离原位最近优先”逐档裁剪（默认 ±64 → ±256 texel，再回落全图）。
      cv2 的 TM_CCORR 走 DFT，成本 ∝ 搜索图面积而与模板大小无关，逐档裁剪把绝大多数搜索
      从 ~9ms 压到 <0.5ms；命中判据、候选校验与最终审计完全不变。
    * carry_pairs：本轮已解决的对不再靠“重扫全图”确认。凡是经 _chart_collides_all 全图校验的
      平移，其涉及的对必已解除；只有未解/缩放过的对需要带入下一轮（几何变了才重扫）。
    * containment_frac：重叠面积 ≥ 较小 chart 面积的该比例视为包含关系。包含关系靠“双方各缩 0.95”
      永远解不开（小 chart 整个在对方凹腔里，缩了还是包含），只会把外层 chart 白缩两轮并触发
      一次全图重扫，故直接记 unresolved 交给整图等比缩放。
    """
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    grid_res = int(grid_res)
    if search_resolution is None:
        search_res = grid_res
    else:
        search_res = max(16, min(grid_res, int(search_resolution)))
    pad_search = int(round(pad_px * (search_res - 1) / float(max(1, grid_res - 1))))
    VT2 = np.array(VT, float, copy=True)
    fixes = []
    both_counts = {}
    ids_by_chart = [_chart_uv_ids(F, FT, g) for g in groups]
    def _bboxes():
        return [_chart_bbox_from_ids(VT2, ids) if ids else (np.array([0.0, 0.0]), np.array([0.0, 0.0]))
                for ids in ids_by_chart]
    bboxes = _bboxes()
    try:
        bb_grid = _ChartBBoxGrid(bboxes)
    except Exception:
        bb_grid = None
    _area_cache = {}

    def _area_tex(ci):
        v = _area_cache.get(ci)
        if v is None:
            v = _chart_uv_area(VT2, F, FT, groups[ci]) * float((grid_res - 1) ** 2)
            _area_cache[ci] = v
        return v
    # 一次栅格化全部 chart 模板，之后每个碰撞对只做局部排除/增量平移，避免每 fix 重画全图 5 万面。
    try:
        occ_idx = _ChartOccupancyIndex(VT2, F, FT, groups, search_res, cached_templates=template_cache,
                                       chart_ids=ids_by_chart)
        if not occ_idx.available:
            occ_idx = None
    except Exception:
        occ_idx = None
    P = search_res - 1
    if out_template_cache is not None and occ_idx is not None:
        try:
            out_template_cache[:] = occ_idx.export_templates(VT2)
        except Exception:
            out_template_cache[:] = []

    def _collides_with_tmp(VTtmp, tgt, others):
        ta = _chart_tris(VTtmp, F, FT, groups[tgt])
        for oc in others:
            tb = _chart_tris(VT2, F, FT, groups[oc])
            n, _s = _pair_overlap(ta, tb)
            if n:
                return True
        return False

    def _bump(key):
        if stats is not None:
            stats[key] = int(stats.get(key, 0)) + 1

    pending = None
    for it in range(max_iters):
        if pending is not None:
            cross = [(k[0], k[1], ar) for k, ar in pending]
            pending = None
            _bump('rounds_carried')
        else:
            cross = find_cross_chart_overlaps(VT2, F, FT, groups)
            _bump('rounds_scanned')
        if not cross:
            break
        pair_area = {}; colliders = {}
        for ga, gb, ar in cross:
            key = (ga, gb) if ga < gb else (gb, ga)
            pair_area[key] = pair_area.get(key, 0.0) + float(ar)
            colliders.setdefault(ga, set()).add(gb)
            colliders.setdefault(gb, set()).add(ga)
        pairs = sorted(pair_area.items(), key=lambda kv: (-kv[1], kv[0]))
        seen = set(); acted = {}; carry = []
        progressed = False; round_clean = True; geometry_changed = False
        for (a, b), ar_pair in pairs:
            if a in seen or b in seen:
                # 该对已被“另一对”接手处理：只有某一方仍是未解/被缩放过时，才需要带入下一轮
                if carry_pairs and (acted.get(a) in ('unresolved', 'shrink', 'both')
                                    or acted.get(b) in ('unresolved', 'shrink', 'both')):
                    carry.append(((a, b), ar_pair))
                continue
            # 选“更小”的一侧移动：面数相同则比较 UV 面积，避免面数相同却把大块 chart
            # 当目标（大块无处可放，会误判为 unresolved 并逼出不必要的整图缩放）
            if len(groups[a]) != len(groups[b]):
                tgt = a if len(groups[a]) < len(groups[b]) else b
            else:
                tgt = a if _area_tex(a) <= _area_tex(b) else b
            others = [oc for oc in colliders.get(tgt, {b}) if oc != tgt]
            # 包含关系判定：重叠面积占较小 chart 面积的大头，说明小块整个落在对方凹腔/覆盖区内
            # （ar_pair / _chart_uv_area 都是 UV 单位²，_area_tex 是 texel²，这里统一回 UV² 比较）
            uv_scale = float((grid_res - 1) ** 2)
            small_area = min(_area_tex(a), _area_tex(b)) / uv_scale if uv_scale > 0 else 0.0
            is_containment = (containment_frac is not None and small_area > 0
                              and float(ar_pair) >= float(containment_frac) * small_area)
            _bump('containment_checked')
            handled = False
            # 1) 优先无损平移：在排除自身后的占位图里找保持形状的空闲位置（近窗→扩档→全图）
            if occ_idx is not None:
                shifts = _free_shifts_auto(occ_idx, tgt, search_res, pad_px=pad_search,
                                           top_k=search_topk, windows=search_windows, stats=stats)
            else:
                occ = _raster_occupancy(VT2, F, FT, groups[tgt], search_res)
                shifts = _find_free_shifts(VT2, F, FT, groups[tgt], occ, search_res, pad_px=pad_search) if occ is not None else []
            for du, dv in shifts:
                VTt = VT2.copy(); VTt[ids_by_chart[tgt]] += np.array([du, dv], float)
                old_bb = bboxes[tgt]
                bboxes[tgt] = _chart_bbox_from_ids(VTt, ids_by_chart[tgt])
                if not _chart_collides_all(VTt, tgt, groups, bboxes, F, FT, grid=bb_grid):
                    VT2 = VTt
                    if occ_idx is not None:
                        tpl = occ_idx.templates[tgt]
                        if tpl is not None:
                            ix = int(round(tpl[1] + du * P)); iy = int(round(tpl[2] + dv * P))
                            occ_idx.set_anchor(tgt, ix, iy)
                    fixes.append(dict(action='relocate', step=it, target=tgt, delta=[float(du), float(dv)],
                                      factor=1.0, pair=(a, b), area=float(ar_pair)))
                    seen.add(tgt); acted[tgt] = 'relocate'; progressed = True; handled = True
                    _bump('relocate_hit'); break
                bboxes[tgt] = old_bb
            if handled:
                continue
            if is_containment:
                # 包含关系：挪小块出不去、缩也缩不开（缩了仍被包住），双方各缩 0.95 只会白缩两层并
                # 触发一次全图重扫；直接记 unresolved，让整图等比缩放去造空隙。
                _bump('containment_hit')
                if allow_shrink:
                    _bump('containment_hit_shrink_on')
                fixes.append(dict(action='unresolved', step=it, target=tgt, factor=1.0,
                                  pair=(a, b), area=float(ar_pair), reason='containment'))
                seen.add(tgt); acted[tgt] = 'unresolved'; round_clean = False
                continue
            if not allow_shrink or (shrink_area_limit is not None
                                    and _area_tex(tgt) > float(shrink_area_limit)):
                # 无损模式（或面积超限的大 chart）：不单独缩，交给调用方整图等比放大空隙后重试
                fixes.append(dict(action='unresolved', step=it, target=tgt, factor=1.0,
                                  pair=(a, b), area=float(ar_pair)))
                seen.add(tgt); acted[tgt] = 'unresolved'; round_clean = False
                continue
            # 2) 无空闲位置：对全部碰撞对象做最小缩放搜索
            ok = False; chosen = None
            for sc in search_factors:
                VTt = VT2.copy(); _scale_chart(VTt, groups[tgt], F, FT, sc)
                if not _collides_with_tmp(VTt, tgt, others):
                    VT2 = VTt
                    bboxes[tgt] = _chart_bbox_from_ids(VT2, ids_by_chart[tgt])
                    if occ_idx is not None:
                        occ_idx.rebuild(tgt, VT2, F, FT, groups)
                    chosen = float(sc); ok = True; break
            if ok:
                fixes.append(dict(action='shrink', step=it, target=tgt, factor=chosen, pair=(a, b), area=float(ar_pair),
                                  ratio=round(float(ar_pair) / small_area, 4) if small_area > 0 else None))
                seen.add(tgt); acted[tgt] = 'shrink'; progressed = True
                _bump('shrink_hit')
                round_clean = False; geometry_changed = True
            elif both_counts.get((a, b), 0) >= 2:
                # 连续两轮“双方各缩 0.95”仍重叠：靠局部缩放无法收口，
                # 不再继续缩（会把 chart 缩到 0.5 以下），交回调用方整图等比缩放。
                _bump('both_exhausted')
                fixes.append(dict(action='unresolved', step=it, target=tgt, factor=1.0,
                                  pair=(a, b), area=float(ar_pair), reason='both_exhausted',
                                  ratio=round(float(ar_pair) / small_area, 4) if small_area > 0 else None))
                seen.add(tgt); acted[tgt] = 'unresolved'; round_clean = False
            else:
                both_counts[(a, b)] = both_counts.get((a, b), 0) + 1
                _scale_chart(VT2, groups[a], F, FT, 0.95)
                _scale_chart(VT2, groups[b], F, FT, 0.95)
                bboxes[a] = _chart_bbox_from_ids(VT2, ids_by_chart[a])
                bboxes[b] = _chart_bbox_from_ids(VT2, ids_by_chart[b])
                if occ_idx is not None:
                    occ_idx.rebuild(a, VT2, F, FT, groups)
                    occ_idx.rebuild(b, VT2, F, FT, groups)
                fixes.append(dict(action='both', step=it, target='both', factor=0.95, pair=(a, b),
                                  area=float(ar_pair), ratio=round(float(ar_pair) / small_area, 4) if small_area > 0 else None))
                seen.add(a); seen.add(b); acted[a] = acted[b] = 'both'
                progressed = True; round_clean = False; geometry_changed = True
                _bump('both_hit')
        if not progressed:
            break
        if round_clean:
            # 本轮全部是经 _chart_collides_all 全图精确校验的无损平移：每个初始碰撞对涉及的
            # chart 都已对自己所有 chart 无重叠，未移动 chart 几何未变，无需再做一次全图扫描。
            break
        if carry_pairs and not geometry_changed and carry:
            # 几何没变：只有上次没解决的对还欠着处理，直接接力，省掉一次全图扫描
            pending = carry
    return VT2, fixes


def relocate_with_uniform_scale_search(V, VT, F, FT, groups=None, scales=(0.96, 0.92), grid_res=2048,
                                       pad_px=2, max_iters=30, search_resolution=1024,
                                       shrink_area_limit=None, small_fix_tol=8, stats=None,
                                       reuse_templates=True):
    """整图等比缩放逐档重试无损平移，返回 (VT2, fixes, used_scale)。

    紧排布局（xatlas bruteForce=False 等）常把空隙压到 1–2 texel，个别中等 chart 无处平移。
    等比缩放 s 把所有 chart 一起缩小（面积 ∝ s²，对所有 chart 一致，不产生局部纹素密度差异），
    同时把 chart 间距放大 (1-s) 倍，通常一两档即可让全部碰撞对无损平移。

    2026-12-18 优化（第六轮）：
    * 各档默认只做无损平移（单档约 5–9s，远快于混入缩放的 ~18s），命中即返回。
    * 默认档位从 1.0 起步改为 0.96 起步：紧排输出必然带着上百对亚像素 sliver 重叠，1.0 档
      在 8 个春琉版本上从未直接收口（实测残余 91 对），纯属白跑一档（省 6–8s/版本）。
    * 未解对数降到 small_fix_tol 以内时不再降档：整图再缩 4% 的密度代价远大于对个别
      chart 局部收尾，直接在当档布局上用 allow_shrink=True 收尾。
    * shrink_area_limit（可选）可把“局部缩放”限制为只作用于小块 chart；默认 None 表示
      收尾阶段允许原有 shrink/both 兜底（数量极少，实测 ≤ 个位数对）。
    * 每档都是“从原始 VT 重新缩放后整档重跑”，布局可复现，不叠加多次平移误差。
    """
    scales = [float(s) for s in scales]
    VT0 = np.array(VT, float, copy=True)
    last = len(scales) - 1
    groups0 = groups if groups is not None else inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    out, keep, used = None, [], scales[0]
    for idx, s in enumerate(scales):
        base = VT0 if s >= 1.0 else (VT0 - 0.5) * s + 0.5
        final_tier = idx == last
        tpl_cache = []
        out, fx = relocate_cross_uv_overlaps(
            V, base, F, FT, groups=groups0, grid_res=grid_res, pad_px=pad_px, max_iters=max_iters,
            search_resolution=search_resolution, allow_shrink=False, stats=stats,
            out_template_cache=tpl_cache if reuse_templates else None)
        unresolved = sum(1 for f in fx if f.get('action') == 'unresolved')
        if s < 1.0:
            for f in fx:
                f['uniform_scale'] = s
        keep, used = [f for f in fx if f.get('action') != 'unresolved'], s
        if unresolved == 0:
            return out, fx, s
        do_finish = final_tier or unresolved <= int(small_fix_tol)
        if not do_finish:
            continue
        # 收尾：允许 shrink/both 兜底（末档放开全部限制，保证一定收口）
        out2, fx2 = relocate_cross_uv_overlaps(
            V, out, F, FT, groups=groups0, grid_res=grid_res, pad_px=pad_px, max_iters=max_iters,
            search_resolution=search_resolution, allow_shrink=True,
            shrink_area_limit=None if final_tier else shrink_area_limit, stats=stats,
            template_cache=tpl_cache if (reuse_templates and tpl_cache) else None)
        left = sum(1 for f in fx2 if f.get('action') == 'unresolved')
        if s < 1.0:
            for f in fx2:
                f['uniform_scale'] = s
        if left == 0:
            return out2, keep + fx2, s
        if final_tier:
            return out2, keep + fx2, s
    return out, keep, used


def resolve_cross_uv_overlaps(V, VT, F, FT, groups=None, max_iters=30,
                              search_factors=(0.999, 0.99, 0.97, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.6, 0.5, 0.4, 0.3)):
    """收缩较小 chart 消解跨 chart 微小重叠；返回 (VT2, fixes)。

    2026-12-18 优化：按 chart 对去重（原实现按三角对循环，同一对在单轮内会被反复 0.95 回退，
    导致少数 chart 被过度缩小、A p99 抬升）；每对只选较小 chart，对全部当前碰撞对象做
    可行缩放搜索（由大到小找最大可行因子），仍不可行才两者各缩 0.95 一次。最终仍以
    whole_atlas_audit 复核。
    """
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    fixes = []

    def _collides_with(VTtmp, tgt, others):
        ta = _chart_tris(VTtmp, F, FT, groups[tgt])
        for oc in others:
            tb = _chart_tris(VT2, F, FT, groups[oc])
            n, _s = _pair_overlap(ta, tb)
            if n:
                return True
        return False

    for it in range(max_iters):
        cross = find_cross_chart_overlaps(VT2, F, FT, groups)
        if not cross:
            break
        pair_area = {}
        colliders = {}
        for ga, gb, ar in cross:
            key = (ga, gb) if ga < gb else (gb, ga)
            pair_area[key] = pair_area.get(key, 0.0) + float(ar)
            colliders.setdefault(ga, set()).add(gb)
            colliders.setdefault(gb, set()).add(ga)
        pairs = sorted(pair_area.items(), key=lambda kv: (-kv[1], kv[0]))
        seen = set(); progressed = False
        for (a, b), _ar in pairs:
            if a in seen or b in seen:
                continue
            tgt = a if len(groups[a]) <= len(groups[b]) else b
            others = colliders.get(tgt, {b})
            others = [oc for oc in others if oc != tgt]
            ok = False; chosen = None
            for sc in search_factors:
                VTt = VT2.copy(); _scale_chart(VTt, groups[tgt], F, FT, sc)
                if not _collides_with(VTt, tgt, others):
                    VT2 = VTt; chosen = float(sc); ok = True; break
            if ok:
                fixes.append(dict(step=it, target=tgt, factor=chosen, pair=(a, b), area=float(_ar)))
                seen.add(tgt); progressed = True
            else:
                # 单侧缩到 0.3 仍相交（多为近重合双层皮面）：双方各缩 0.95 一次，下一轮重算
                _scale_chart(VT2, groups[a], F, FT, 0.95)
                _scale_chart(VT2, groups[b], F, FT, 0.95)
                fixes.append(dict(step=it, target='both', factor=0.95, pair=(a, b), area=float(_ar)))
                seen.add(a); seen.add(b); progressed = True
        if not progressed:
            break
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



def _build_exact_tri_index(VT, F, FT, exclude=(), grid=64):
    """为既有三角面建精确重叠查询索引（非栅格）：按 bbox 分桶，超大跨度面单独存 big。

    栅格占位会把 <1px 的薄片三角漏画；fill 候选位置最终需经本索引做精确三角相交复核。
    """
    VT = np.asarray(VT, float)
    exclude = set(int(x) for x in exclude)
    G = int(grid); cell = 1.0 / G
    buckets = {}; big = []

    def _add(x0, y0, x1, y1, x2, y2):
        lox = min(x0, x1, x2); hix = max(x0, x1, x2)
        loy = min(y0, y1, y2); hiy = max(y0, y1, y2)
        ix0 = max(0, min(G - 1, int(np.floor(lox * G))))
        ix1 = max(0, min(G - 1, int(np.floor(hix * G))))
        iy0 = max(0, min(G - 1, int(np.floor(loy * G))))
        iy1 = max(0, min(G - 1, int(np.floor(hiy * G))))
        pts = (x0, y0, x1, y1, x2, y2)
        if (ix1 - ix0 + 1) * (iy1 - iy0 + 1) > 64:
            big.append(pts)
            return
        for iy in range(iy0, iy1 + 1):
            for ix in range(ix0, ix1 + 1):
                buckets.setdefault((ix, iy), []).append(pts)

    for fi in range(len(F)):
        if fi in exclude:
            continue
        t = [int(x) for x in FT[fi]]
        p0 = VT[t[0]]
        for k in range(1, len(t) - 1):
            p1 = VT[t[k]]; p2 = VT[t[k + 1]]
            x0 = float(p0[0]); y0 = float(p0[1])
            x1 = float(p1[0]); y1 = float(p1[1])
            x2 = float(p2[0]); y2 = float(p2[1])
            a2 = abs((x1 - x0) * (y2 - y0) - (y1 - y0) * (x2 - x0))
            if a2 <= 1e-18:
                continue
            _add(x0, y0, x1, y1, x2, y2)
    return dict(G=G, cell=cell, buckets=buckets, big=big)


def _tri_within_bbox(pts, lox, hix, loy, hiy, eps):
    x0, y0, x1, y1, x2, y2 = pts
    return not (max(x0, x1, x2) < lox - eps or min(x0, x1, x2) > hix + eps
                or max(y0, y1, y2) < loy - eps or min(y0, y1, y2) > hiy + eps)


def _tri_overlaps_index(pts, index, area_tol=1e-15, eps=1e-12):
    """判断候选三角 pts 是否与索引中的任一既有三角有正面积重叠（bbox 预筛 + 精确相交）。"""
    if not isinstance(pts, (tuple, list)):
        pts = np.asarray(pts, float)
        x0, y0, x1, y1, x2, y2 = (float(v) for v in pts.reshape(-1))
    else:
        x0, y0, x1, y1, x2, y2 = (float(v) for v in pts)
    lo0 = min(x0, x1, x2); hi0 = max(x0, x1, x2)
    lo1 = min(y0, y1, y2); hi1 = max(y0, y1, y2)
    G = index['G']
    ix0 = max(0, min(G - 1, int(np.floor((lo0 - eps) * G))))
    ix1 = max(0, min(G - 1, int(np.floor((hi0 + eps) * G))))
    iy0 = max(0, min(G - 1, int(np.floor((lo1 - eps) * G))))
    iy1 = max(0, min(G - 1, int(np.floor((hi1 + eps) * G))))

    def _hits(q):
        if not _tri_within_bbox(q, lo0, hi0, lo1, hi1, eps):
            return False
        ok, _ar = inj.tri_positive_overlap((x0, y0, x1, y1, x2, y2), q, area_tol=area_tol, eps=eps)
        return bool(ok)

    for iy in range(iy0, iy1 + 1):
        for ix in range(ix0, ix1 + 1):
            for q in index['buckets'].get((ix, iy), ()):
                if _hits(q):
                    return True
    for q in index['big']:
        if _hits(q):
            return True
    return False


class _ExactTriBBoxIndex:
    """fill 候选精确复核索引：均匀三角网格一次性向量化建 AABB 数组（非栅格、不丢薄片三角）。

    与 `_build_exact_tri_index` + `_tri_overlaps_index` 判据完全一致：
      * 跳过 exclude 面与 |area2|<=1e-18 的退化扇区（同旧索引）；
      * 候选先按 AABB（eps 容差，等价 `_tri_within_bbox`）过滤，再逐候选调 tri_positive_overlap。
    旧索引逐面 Python 循环建 6 万格桶（常服-v2 0.28s/次，fill 时通常只有 1–10 个候选要复核）；
    这里建表 O(n) 向量化 + 每次查询布尔筛全表（5 万三角 <1ms），非等长/多边形/异常时回退旧索引。
    """

    def __init__(self, VT, F, FT, exclude=()):
        self.fallback = None
        self.ids = None
        VTn = np.asarray(VT, float)
        ex = set(int(x) for x in exclude)
        n = len(F)
        try:
            Fa = np.asarray(F, dtype=np.int64)
            Ta = np.asarray(FT, dtype=np.int64)
            if (Fa.ndim == 2 and Fa.shape[1] == 3 and Ta.shape == Fa.shape
                    and Fa.shape[0] == n):
                A = VTn[Ta]
                a2 = ((A[:, 1, 0] - A[:, 0, 0]) * (A[:, 2, 1] - A[:, 0, 1])
                      - (A[:, 1, 1] - A[:, 0, 1]) * (A[:, 2, 0] - A[:, 0, 0]))
                keep = np.abs(a2) > 1e-18
                if ex:
                    for fi in ex:
                        if 0 <= fi < n:
                            keep[fi] = False
                self.ids = np.flatnonzero(keep)
                Q = A[self.ids]
                self.x = Q[:, :, 0].copy(); self.y = Q[:, :, 1].copy()
                self.minx = self.x.min(1); self.maxx = self.x.max(1)
                self.miny = self.y.min(1); self.maxy = self.y.max(1)
                return
        except Exception:
            pass
        self.fallback = _build_exact_tri_index(VT, F, FT, exclude=exclude)

    def overlaps(self, pts, area_tol=1e-15, eps=1e-12):
        """候选三角 pts（3×2 数组或 6 元组）是否与任一既有三角有正面积重叠。"""
        if self.fallback is not None:
            return _tri_overlaps_index(pts, self.fallback, area_tol=area_tol, eps=eps)
        if not isinstance(pts, (tuple, list)):
            arr = np.asarray(pts, float).reshape(-1)
            x0, y0, x1, y1, x2, y2 = (float(v) for v in arr[:6])
        else:
            x0, y0, x1, y1, x2, y2 = (float(v) for v in pts)
        lo0 = min(x0, x1, x2); hi0 = max(x0, x1, x2)
        lo1 = min(y0, y1, y2); hi1 = max(y0, y1, y2)
        if len(self.minx) == 0:
            return False
        cand = np.flatnonzero((self.maxx >= lo0 - eps) & (self.minx <= hi0 + eps)
                              & (self.maxy >= lo1 - eps) & (self.miny <= hi1 + eps))
        if len(cand) == 0:
            return False
        q = (x0, y0, x1, y1, x2, y2)
        xs = self.x; ys = self.y
        for i in cand:
            qi = (float(xs[i, 0]), float(ys[i, 0]), float(xs[i, 1]), float(ys[i, 1]),
                  float(xs[i, 2]), float(ys[i, 2]))
            ok, _ar = inj.tri_positive_overlap(q, qi, area_tol=area_tol, eps=eps)
            if ok:
                return True
        return False


def fill_zero_uv_faces_free(VT, F, FT, faces, grid_res=2048, pad_px=2,
                            tri_half=0.0009, tri_h=0.0018, spacing_px=None):
    """把零 UV / 丢弃面放进既有图集的空闲区域（不缩放整张图集），保持原图集 UV 坐标与尺度不变。

    与 fill_zero_uv_faces（右侧预留条带 + 整图 ×(1-reserve_w)）互补：当 atlas 利用率 <1 且存在
    空隙时优先用本函数，覆盖率/纹素密度不因整图缩小而损失。做法：栅格化除目标面外的所有面并膨胀
    pad_px 像素 → 欧氏距离变换找离占用区足够远的中心 → 贪心选相互间距足够的空位（并对每个候选做
    精确三角相交复核，避免栅格漏画的薄片三角被压入）→ 每个目标三角写入 3 个新 vt（独立微 chart）。
    仅支持三角面。返回 (VT2, FT2, meta)。
    """
    faces = [int(x) for x in faces]
    if not faces:
        return np.array(VT, float, copy=True), [list(x) for x in FT], dict(filled=0, method='free', positions=[])
    non_tri = [fi for fi in faces if len(F[int(fi)]) != 3]
    if non_tri:
        raise ValueError('fill_zero_uv_faces_free 仅支持三角面，收到非三角面: %r' % non_tri[:5])
    try:
        from scipy.ndimage import distance_transform_edt, binary_dilation
    except Exception as e:  # 无 scipy 时由调用方回退到 fill_zero_uv_faces
        raise RuntimeError('fill_zero_uv_faces_free 需要 scipy.ndimage: %s' % e)
    R = int(grid_res); P = R - 1
    occ = _raster_occupancy(np.asarray(VT, float), F, FT, faces, R)
    if occ is None:
        raise RuntimeError('fill_zero_uv_faces_free 需要 PIL 栅格化')
    tri_index = _ExactTriBBoxIndex(VT, F, FT, exclude=faces)
    dil = binary_dilation(occ.astype(bool), structure=np.ones((2 * pad_px + 1, 2 * pad_px + 1), dtype=bool))
    try:
        import cv2
        # DIST_MASK_PRECISE 与 scipy EDT 的阈值结果逐像素一致，2048² 上快约 10×
        dist = cv2.distanceTransform((~dil).astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
    except Exception:
        dist = distance_transform_edt(~dil)
    max_rad_px = float(np.hypot(tri_half, tri_h * 0.5) * P)
    r_need = int(np.ceil(max_rad_px)) + 1
    margin = r_need + 2
    if spacing_px is None:
        spacing_px = int(2 * r_need + 4)
    ys, xs = np.nonzero(dist >= float(r_need))
    keep = (ys >= margin) & (ys <= R - 1 - margin) & (xs >= margin) & (xs <= R - 1 - margin)
    ys, xs = ys[keep], xs[keep]

    def _micro_tri(cy, cx):
        c_u, c_v = cx / float(P), cy / float(P)
        p = np.array([[c_u - tri_half, c_v - tri_h * 0.5],
                      [c_u + tri_half, c_v - tri_h * 0.5],
                      [c_u, c_v + tri_h * 0.5]], float)
        a2 = ((p[1, 0] - p[0, 0]) * (p[2, 1] - p[0, 1])
              - (p[1, 1] - p[0, 1]) * (p[2, 0] - p[0, 0]))
        if a2 < 0:
            p[[1, 2]] = p[[2, 1]]
        return c_u, c_v, p

    # 确定性贪心：按距左下角（与原右侧条带偏好接近：x 大优先、y 升序）扫描；保持相互间距 ≥ spacing_px
    order = np.lexsort((ys, -xs))
    chosen = []
    sp2 = float(spacing_px) ** 2
    for k in order:
        cy, cx = int(ys[k]), int(xs[k])
        ok = True
        for (py, px, _pu, _pv, _pp) in chosen:
            if (cy - py) ** 2 + (cx - px) ** 2 < sp2:
                ok = False; break
        if not ok:
            continue
        c_u, c_v, p = _micro_tri(cy, cx)
        if tri_index.overlaps(p):
            continue
        chosen.append((cy, cx, c_u, c_v, p))
        if len(chosen) >= len(faces):
            break
    if len(chosen) < len(faces):
        raise RuntimeError('fill_zero_uv_faces_free 空闲位置不足：需要 %d 仅找到 %d（grid_res=%d）' % (len(faces), len(chosen), R))
    VT2 = np.array(VT, float, copy=True)
    FT2 = [list(map(int, row)) for row in FT]
    positions = []
    for k, fi in enumerate(faces):
        _cy, _cx, c_u, c_v, p = chosen[k]
        start = len(VT2)
        VT2 = np.vstack([VT2, p])
        FT2[fi] = [start, start + 1, start + 2]
        positions.append([round(float(c_u), 6), round(float(c_v), 6)])
    return VT2, FT2, dict(filled=len(faces), method='free', grid_res=R, pad_px=pad_px,
                          r_need_px=r_need, spacing_px=spacing_px, positions=positions)


def xatlas_pack_existing(V, VT, F, FT, padding=2, resolution=2048, brute_force=True,
                         rotate_charts=False, rotate_charts_to_axis=False,
                         preserve_aspect=True):
    """用 xatlas 原生 packer 重排已有 UV（必须已是三角面、V/VT 按 chart 拆缝）。返回 packed dict。

    xatlas.get_mesh 返回的 UV 按 atlas.width/atlas.height 分别归一化到 [0,1]；若只把结果当方形
    [0,1]² 使用，非方形 atlas 会把所有 chart 非等比拉伸。preserve_aspect=True（默认）时按
    max(width,height) 做 letterbox 映射回正方形纹理（u*=width/max, v*=height/max），保持物理
    texel 形状；meta 中记录 atlas_width/atlas_height/atlas_aspect/square_scale/square_utilization。
    """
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
    uv = np.asarray(uv, float)
    w = int(getattr(atlas, 'width', 0) or 0)
    h = int(getattr(atlas, 'height', 0) or 0)
    raw_util = float(atlas.utilization)
    scale = [1.0, 1.0]
    square_util = raw_util
    if preserve_aspect and w > 0 and h > 0:
        m = float(max(w, h))
        sx, sy = w / m, h / m
        if w != h:
            uv = np.clip(uv * np.array([sx, sy], float), 0.0, 1.0)
            scale = [float(sx), float(sy)]
            square_util = raw_util * (w * h) / (m * m)
    meta = dict(utilization=raw_util, xatlas_charts=int(atlas.chart_count),
                atlas_width=w, atlas_height=h,
                atlas_aspect=(float(w) / float(h) if h > 0 else 0.0),
                atlas_square=(w == h and w > 0),
                preserve_aspect=bool(preserve_aspect),
                square_scale=scale, square_utilization=float(square_util))
    return dict(V=Vp, VT=uv, F=Fp, FT=np.array([list(r) for r in Fp], dtype=object),
                meta=meta)


def _charts_fast_legal_mask(V, VT, F, FT, groups, zero_tol=1e-12, area_tol=1e-12, eps=1e-12,
                            check_overlaps=True):
    """批量预检：返回 bool 数组 (n_charts,)，True 表示该 chart 必满足 exact_legal(audit_faces(...))。

    充分条件而非等价条件——任一条件不满足即置 False，交回完整 audit_faces 复核，故不存在假阳性。
      1) 角点齐全：FT 角点无 -1，且 F/FT 每面顶点数一致、>= 3；
      2) 所有扇区三角 area2 > max(zero_tol, 2e-12, 2*area_tol)：严格正、非退化 →
         flipped/degenerate/whole_island_mirrored 全 0；
      3) 图内 3D 边方向一致：恰好 2 面共享的无向边必须被两面反向遍历。face_orientation_parity
         只在这类边上建 rel（同向 rel=1），无 rel=1 边 → 全分量 par=0 → reversed_winding 为空 →
         canonical 符号=raw 符号 → canonical_flipped / canonical_whole_island_mirrored 也全 0；
      4) check_overlaps=True 时：图内无正面积重叠（一次全图 find_overlaps_arrays 取 gi 相同的对）。
    阈值与 eps 同 audit_faces/find_overlaps；_tri_arrays 的 |area2|>2e-12 过滤也一致。
    等长行（三角/四边网格）走纯 numpy 快路径；不等长行退回通用路径。
    """
    nc = len(groups)
    ok = np.ones(nc, dtype=bool)
    if nc == 0:
        return ok
    flat_faces = []; flat_gi = []
    for ci, faces in enumerate(groups):
        for fi in faces:
            flat_faces.append(int(fi)); flat_gi.append(ci)
    nf = len(flat_faces)
    if nf == 0:
        return ok
    VTf = np.asarray(VT, float)
    flat_gi = np.asarray(flat_gi, np.int64)
    thr = max(float(zero_tol), 2e-12, 2.0 * float(area_tol))
    fast = False
    try:
        Fa_all = np.asarray(F, dtype=np.int64)
        Ta_all = np.asarray(FT, dtype=np.int64)
        if (Fa_all.ndim == 2 and Ta_all.shape == Fa_all.shape and Fa_all.shape[1] >= 3
                and Fa_all.shape[0] == len(F)):
            fast = True
    except Exception:
        fast = False
    if fast:
        ff = np.asarray(flat_faces, np.int64)
        Fa = Fa_all[ff]; Ta = Ta_all[ff]
        m = Fa.shape[1]
        bad_face = (Ta < 0).any(1)
        if bad_face.any():
            ok[flat_gi[bad_face]] = False
        # 扇区三角 (k=1..m-2)：一次性算出每面 (m-2) 个扇区
        if m >= 3:
            nfan = m - 2
            kk = np.arange(1, m - 1, dtype=np.int64)
            fidx = np.repeat(np.arange(nf, dtype=np.int64), nfan)
            kv = np.tile(kk, nf)
            vid3 = np.stack([Fa[fidx, 0], Fa[fidx, kv], Fa[fidx, kv + 1]], 1)
            tid3 = np.stack([Ta[fidx, 0], Ta[fidx, kv], Ta[fidx, kv + 1]], 1)
            A3 = VTf[tid3]
            a2 = ((A3[:, 1, 0] - A3[:, 0, 0]) * (A3[:, 2, 1] - A3[:, 0, 1])
                  - (A3[:, 1, 1] - A3[:, 0, 1]) * (A3[:, 2, 0] - A3[:, 0, 0]))
            bad_tri = a2 <= thr
            if bad_tri.any():
                ok[flat_gi[fidx[bad_tri]]] = False
        # 图内 3D 边方向一致
        efrom = Fa.ravel()
        eto = Fa[:, list(range(1, m)) + [0]].ravel()
        eg = np.repeat(flat_gi, m)
        nv = int(Fa.max()) + 1 if Fa.size else 1
        lo = np.minimum(efrom, eto); hi = np.maximum(efrom, eto)
        key = (eg * nv + lo) * nv + hi
        direction = (efrom < eto)
        order = np.argsort(key, kind='stable')
        ks = key[order]; ds = direction[order]; gs = eg[order]
        b = np.r_[True, ks[1:] != ks[:-1]]
        gstart = np.flatnonzero(b); gend = np.r_[gstart[1:], len(ks)]
        two = (gend - gstart) == 2
        if two.any():
            p0 = gstart[two]; p1 = gend[two] - 1
            same = ds[p0] == ds[p1]
            if same.any():
                ok[gs[p0[same]]] = False
    else:
        Fobj = F if isinstance(F, np.ndarray) and F.dtype == object else np.asarray(F, dtype=object)
        FTobj = FT if isinstance(FT, np.ndarray) and FT.dtype == object else np.asarray(FT, dtype=object)
        lensF = np.fromiter((len(Fobj[fi]) for fi in flat_faces), np.int64, count=nf)
        lensT = np.fromiter((len(FTobj[fi]) for fi in flat_faces), np.int64, count=nf)
        bad_face = (lensF < 3) | (lensT != lensF)
        if bad_face.any():
            ok[flat_gi[bad_face]] = False
        ft_neg = np.fromiter((1 if any(int(t) < 0 for t in FTobj[fi]) else 0 for fi in flat_faces),
                             np.int8, count=nf)
        if ft_neg.any():
            ok[flat_gi[ft_neg.astype(bool)]] = False
        cornersF = np.fromiter((int(v) for fi in flat_faces for v in Fobj[fi]), np.int64)
        startsF = np.zeros(nf, np.int64)
        if nf > 1:
            np.cumsum(lensF[:-1], out=startsF[1:])
        nfan = np.maximum(lensF - 2, 0)
        tot = int(nfan.sum())
        if tot > 0:
            fidx = np.repeat(np.arange(nf, dtype=np.int64), nfan)
            kfan = np.arange(tot, dtype=np.int64) - np.repeat(np.cumsum(nfan) - nfan, nfan) + 1
            ia = startsF[fidx]; ib = ia + kfan; ic = ib + 1
            cornersT = np.fromiter((int(t) for fi in flat_faces for t in FTobj[fi]), np.int64)
            tid3 = np.stack([cornersT[ia], cornersT[ib], cornersT[ic]], 1)
            A3 = VTf[tid3]
            a2 = ((A3[:, 1, 0] - A3[:, 0, 0]) * (A3[:, 2, 1] - A3[:, 0, 1])
                  - (A3[:, 1, 1] - A3[:, 0, 1]) * (A3[:, 2, 0] - A3[:, 0, 0]))
            bad_tri = a2 <= thr
            if bad_tri.any():
                ok[flat_gi[fidx[bad_tri]]] = False
        # 图内 3D 边方向一致
        ef = np.repeat(np.arange(nf, dtype=np.int64), lensF)
        ek = np.arange(len(cornersF), dtype=np.int64) - np.repeat(startsF, lensF)
        elen = lensF[ef]
        efrom = cornersF
        eto = cornersF[np.repeat(startsF, lensF) + ((ek + 1) % elen)]
        nv = int(cornersF.max()) + 1 if len(cornersF) else 1
        eg = flat_gi[ef]
        lo = np.minimum(efrom, eto); hi = np.maximum(efrom, eto)
        key = (eg * nv + lo) * nv + hi
        direction = (efrom < eto)
        order = np.argsort(key, kind='stable')
        ks = key[order]; ds = direction[order]; gs = eg[order]
        if len(ks):
            b = np.r_[True, ks[1:] != ks[:-1]]
            gstart = np.flatnonzero(b); gend = np.r_[gstart[1:], len(ks)]
            two = (gend - gstart) == 2
            if two.any():
                p0 = gstart[two]; p1 = gend[two] - 1
                same = ds[p0] == ds[p1]
                if same.any():
                    ok[gs[p0[same]]] = False
    # 4) 图内正面积重叠
    if check_overlaps:
        try:
            A_arr, gi_arr, _fa = _tri_arrays(VT, F, FT, groups)
            if len(A_arr) >= 2:
                pairs, _ar, _by = inj.find_overlaps_arrays(A_arr, area_tol=area_tol, eps=eps,
                                                           max_pairs=200000, gi=gi_arr, pair_mode='same')
                if len(pairs) >= 200000:
                    ok[:] = False  # 截断时可能漏掉后续图内对，整体交回完整审计
                elif pairs:
                    ia = np.fromiter((p[0] for p in pairs), np.int64, len(pairs))
                    ib = np.fromiter((p[1] for p in pairs), np.int64, len(pairs))
                    same_chart = gi_arr[ia] == gi_arr[ib]
                    if same_chart.any():
                        ok[np.unique(gi_arr[ia[same_chart]])] = False
        except Exception:
            ok[:] = False
    return ok


def whole_atlas_audit(V, VT, F, FT, zero_tol=1e-12, area_tol=1e-12, eps=1e-12,
                      include_pairs=True, max_pairs=200000, groups=None):
    """逐 chart 精确合法性聚合 + 全图精确重叠（跨 chart 也计入）。

    groups：可选的预计算 chart 分组（`chart_groups_from_corners` 结果）。分组只依赖 F/FT
    的角点共享关系、与 VT 无关，调用方在 VT 反复变化的收敛循环里可复用同一份（省 ~0.24s/次）。
    """
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    agg = collections.Counter()
    for _k in ('canonical_flipped_faces', 'flipped_faces', 'degenerate_triangles',
               'canonical_whole_island_mirrored'):
        agg[_k] = 0
    nonoverlap_ok = []
    # 向量化充分条件预检：通过者计数必全 0 且 exact_legal 必真（图内重叠由下方全图 find_overlaps 另行计入）
    fast_ok = _charts_fast_legal_mask(V, VT, F, FT, groups, zero_tol=zero_tol, area_tol=area_tol,
                                      eps=eps, check_overlaps=False)
    for ci, faces in enumerate(groups):
        if fast_ok[ci]:
            nonoverlap_ok.append(True)
            continue
        r = inj.audit_faces(V, VT, F, FT, faces, zero_tol=zero_tol, area_tol=area_tol, eps=eps,
                            include_pairs=include_pairs, check_overlaps=False)
        for k in ('canonical_flipped_faces', 'flipped_faces', 'degenerate_triangles',
                  'canonical_whole_island_mirrored'):
            agg[k] += int(r[k])
        nonoverlap_ok.append(exact_legal(r))
    # 2026-12-18（第九轮）：走 _tri_arrays + find_overlaps_arrays（省去 5 万个三角 dict 的构建，
    # 与 _tri_records/find_overlaps 同判据同索引顺序：三角按 chart→面→扇区顺序，过滤 |area2|>2e-12）
    A_arr, gi_arr, _fa_arr = _tri_arrays(VT, F, FT, groups)
    pairs, parea, _by = inj.find_overlaps_arrays(A_arr, area_tol=area_tol, eps=eps, max_pairs=max_pairs)
    within_counts = collections.Counter()
    cross = 0
    for a, b, _ar in pairs:
        ga = int(gi_arr[a]); gb = int(gi_arr[b])
        if ga == gb:
            within_counts[ga] += 1
        else:
            cross += 1
    agg['overlap_pairs'] = int(sum(within_counts.values()))
    bad = [ci for ci in range(len(groups))
           if (not nonoverlap_ok[ci]) or within_counts.get(ci, 0) > 0]
    return dict(charts=len(groups), faces=len(F), triangles=len(A_arr), within=dict(agg),
                bad_charts=len(bad), bad_chart_ids=list(bad),
                whole_pairs=len(pairs), cross_chart_pairs=cross,
                whole_area=float(parea), audit_legal=(len(bad) == 0 and len(pairs) == 0))


def find_zero_area_triangles(V, F, area_tol=1e-14):
    """扇形三角化全部面，返回三维面积 <= area_tol 的三角面顶点索引列表 [[i,j,k], ...]。

    2026-12-18（第九轮）：整条路径向量化——先把全部面的顶点索引摊平成角点数组，用
    repeat/cumsum 生成每个面的扇区三角 (start, start+k, start+k+1)，再一次批量叉积筛零面积。
    三角网格与多边形网格（白模 ref_F 含四边面）统一走此路，判据（0.5*||(V1-V0)×(V2-V0)||
    <= area_tol）与输出顺序（面序优先、扇区 k 升序）与原逐面 Python 循环逐条一致：
    白模 28,886 面（20,646 四边 + 8,240 三角）0.742s → 0.018s（41×）。
    仅在行内容无法转成整型（异常输入）时退回原逐面循环。
    """
    n = len(F)
    if n == 0:
        return []
    V = np.asarray(V, float)
    try:
        lens = np.fromiter((len(f) for f in F), dtype=np.int64, count=n)
        if int(lens.max()) < 3:
            return []
        corners = np.fromiter((int(x) for f in F for x in f), dtype=np.int64)
        starts = np.zeros(n, dtype=np.int64)
        np.cumsum(lens[:-1], out=starts[1:])
        nfan = np.maximum(lens - 2, 0)
        tot = int(nfan.sum())
        if tot == 0:
            return []
        fi = np.repeat(np.arange(n, dtype=np.int64), nfan)
        k = np.arange(tot, dtype=np.int64) - np.repeat(np.cumsum(nfan) - nfan, nfan) + 1
        ia = starts[fi]
        ib = ia + k
        ic = ib + 1
        v0 = corners[ia]; v1 = corners[ib]; v2 = corners[ic]
        p0 = V[v0]
        c = np.cross(V[v1] - p0, V[v2] - p0)
        a = 0.5 * np.sqrt((c * c).sum(1))
        idx = np.nonzero(a <= area_tol)[0]
        return [[int(v0[i]), int(v1[i]), int(v2[i])] for i in idx]
    except Exception:
        pass
    out = []
    for fi in range(n):
        f = [int(x) for x in F[fi]]
        if len(f) < 3:
            continue
        p0 = V[f[0]]
        for k in range(1, len(f) - 1):
            a = 0.5 * float(np.linalg.norm(np.cross(V[f[k]] - p0, V[f[k + 1]] - p0)))
            if a <= area_tol:
                out.append([f[0], f[k], f[k + 1]])
    return out


def append_zero_area_triangles(V, VT, F, FT, ref_V, triangles):
    """把三维零面积三角面从参考网格补入当前图集（独立 V + 全 0 UV 占位，后续由 fill 分配）。"""
    if not triangles:
        return V, VT, F, FT
    V2 = np.asarray(V, float)
    VT2 = np.asarray(VT, float)
    F2 = [list(map(int, row)) for row in F]
    FT2 = [list(map(int, row)) for row in FT]
    R = np.asarray(ref_V, float)
    for tri in triangles:
        start_v = len(V2)
        V2 = np.vstack([V2, R[[int(x) for x in tri]]])
        start_t = len(VT2)
        VT2 = np.vstack([VT2, np.zeros((3, 2), float)])
        F2.append([start_v, start_v + 1, start_v + 2])
        FT2.append([start_t, start_t + 1, start_t + 2])
    return V2, VT2, np.array(F2, dtype=object), np.array(FT2, dtype=object)


def write_uv_obj(path, V, VT, F, FT):
    """按 OBJ v/vt/f 写出带 UV 的三角/多边形网格（VT 用 12 位小数避免微小 chart 舍入引入重叠）。"""
    with open(path, 'w') as fh:
        for p in V:
            fh.write('v %.8f %.8f %.8f\n' % tuple(p[:3]))
        for t in VT:
            fh.write('vt %.12f %.12f\n' % tuple(t[:2]))
        for fi in range(len(F)):
            vs = [int(v) + 1 for v in F[fi]]
            ts = [int(t) + 1 for t in FT[fi]]
            fh.write('f ' + ' '.join('%d/%d' % (vs[j], ts[j]) for j in range(len(vs))) + '\n')


def final_audit_gate(R, allow_illegal=False):
    """最终精确审计门禁：audit_legal=False 时显式抛错（避免非法 UV 静默落盘）。"""
    if allow_illegal or bool(R.get('audit_legal', False)):
        return R
    raise RuntimeError('whole_atlas_audit 未通过: audit_legal=False bad_charts=%s whole_pairs=%s '
                       'cross_chart_pairs=%s whole_area=%.6g' % (
                           R.get('bad_charts', '?'), R.get('whole_pairs', '?'),
                           R.get('cross_chart_pairs', '?'), float(R.get('whole_area', 0.0))))


def _ft_copy_object_array(FT):
    """把 FT 变成 np object 数组（每行浅拷贝成 list）。下游只整行替换不原地改行；比逐元素 map(int) 快 ~2–3×。"""
    out = np.empty(len(FT), dtype=object)
    for i, row in enumerate(FT):
        out[i] = list(row)
    return out


def converge_atlas_legality(V, VT, F, FT, grid_res=2048, pad_px=2, max_iters=30,
                            max_rounds=2, include_pairs=True):
    """对全图做闭环合法性收敛：精确审计 → 拆分 chart 内非法图（xatlas 亚像素重叠）→ 平移/缩放分离跨图重叠 → 复审计。

    返回 (VT2, FT2, log)；log 含 repaired/converged/rounds/final_audit。最多做 1 次初始审计 +
    max_rounds 轮修复；仍不合法时由 final_audit_gate 决定是否报错（本函数本身不 raise）。

    2026-12-18（第九轮）：chart 分组只依赖 F/FT 的角点共享关系、与 VT 无关，循环内只算一次并
    透传给 whole_atlas_audit / relocate_cross_uv_overlaps；仅当 repair 改了 FT2 时重算。
    """
    VT2 = np.array(VT, float, copy=True)
    FT2 = _ft_copy_object_array(FT)
    groups = inj.chart_groups_from_corners(F, FT2, list(range(len(F))))
    rounds = []; repaired = False; converged = False; R = None
    rel_stats = {}
    for r in range(int(max_rounds) + 1):
        R = whole_atlas_audit(V, VT2, F, FT2, include_pairs=include_pairs, groups=groups)
        entry = dict(round=r, audit_legal=bool(R['audit_legal']),
                     bad_charts=int(R['bad_charts']), whole_pairs=int(R['whole_pairs']),
                     cross_chart_pairs=int(R['cross_chart_pairs']),
                     whole_area=float(R['whole_area']))
        rounds.append(entry)
        if R['audit_legal']:
            converged = True
            break
        if r >= int(max_rounds):
            break
        acted = False
        if R['bad_charts'] > 0:
            # xatlas 的半像素吸附可能在 chart 内制造亚像素重叠：先拆成精确合法子 chart
            VTn, FTn, st = repair_illegal_charts(V, VT2, F, FT2,
                                                 bad_chart_ids=R.get('bad_chart_ids'))
            VT2, FT2 = VTn, FTn
            groups = inj.chart_groups_from_corners(F, FT2, list(range(len(F))))
            entry['repair'] = dict(charts_in=int(st['charts_in']), bad_in=int(st['bad_in']),
                                   charts_out=int(st['charts_out']), subcharts=int(st['subcharts']),
                                   elapsed_s=st.get('elapsed_s'))
            repaired = True
            acted = True
        # 拆分后的子 chart 可能彼此重叠，或 fill 后残留跨 chart 重叠：统一做精确 relocate/scale
        VT_r, fixes = relocate_cross_uv_overlaps(V, VT2, F, FT2, groups=groups, grid_res=grid_res,
                                                 pad_px=pad_px, max_iters=max_iters, stats=rel_stats)
        if fixes:
            VT2 = VT_r
            entry['relocate'] = dict(
                n=len(fixes),
                actions=dict(collections.Counter(f.get('action', 'shrink') for f in fixes)),
                factors=dict(collections.Counter(str(round(f['factor'], 3)) for f in fixes)))
            acted = True
        if not acted:
            break
    log = dict(repaired=repaired, converged=converged, rounds=rounds,
               final_audit=R, vt_delta=int(len(VT2) - len(VT)),
               relocate_branch_stats=rel_stats)
    return VT2, FT2, log


def legalize_atlas_pipeline(V, VT, F, FT, ref_V=None, ref_F=None, padding=2, resolution=2048,
                            brute_force=True, rotate_charts=False, rotate_charts_to_axis=False,
                            zero3_area_tol=1e-14, fill_grid_res=2048, fill_pad_px=2,
                            tri_half=0.0009, tri_h=0.0018, max_iters=30, include_pairs=True,
                            repair_greedy_max_faces=256, merge_same_parent_charts=False,
                            merge_check_cross_overlap=False, merge_thresholds=None,
                            merge_max_merges=None, merge_verbose=False,
                            postpack_max_rounds=2, strict_final_audit=True,
                            relocate_scale_search=None, relocate_shrink_area_limit=None,
                            relocate_small_fix_tol=8):
    """端到端 UV 合法化/重排料编排（不绑定任何资产路径）。

    输入为已有 UV 候选图集（三角/多边形均可，内部需为三角化面；候选可由 G2/旧 xatlas/Blender 产出），
    可选 ref_V/ref_F 为原始白模，用于补回三维零面积三角面（受 zero3_area_tol 控制）。
    merge_same_parent_charts=True 时在修复与 xatlas 重排之间调用 uv_merge_engine，把同一原始 chart 拆出的
    相邻合法子片按质量门合并回去（merge_check_cross_overlap/merge_thresholds/merge_max_merges 透传）。
    postpack_max_rounds 控制 xatlas/fill 后的闭环收敛轮数；strict_final_audit=True（默认）时最终精确审计
    不合法会抛 RuntimeError，不再返回看似成功的非法结果。
    relocate_scale_search：紧排布局（如 brute_force=False）缺少平移空隙时，先整图等比缩放至该序列中的
    因子再重做无损平移（等比缩放对所有 chart 一致，不引入局部密度差异）；某一档全部平移成功即停止，
    残余少数仍放不下的碰撞对才回退到单独 shrink/both。None（默认）保持原行为。
    返回 dict(V, VT, F, FT, log)；log 字段兼容蛋糕店员报告结构，便于跨资产复用。
    """
    base_F, base_V = len(F), len(V)
    stage_t0 = time.time(); stage_elapsed = {}
    zero3 = find_zero_area_triangles(ref_V, ref_F, area_tol=zero3_area_tol) if (ref_V is not None and ref_F is not None) else []
    log = dict(base=dict(F=base_F, V=base_V, zero3_faces_in_white=len(zero3)))

    # 1) exact audit + fast whole-atlas repair (spatial PCA split for large illegal charts,
    #    positive-area fix for negative/degenerate single faces); align V/VT for xatlas.
    if merge_same_parent_charts:
        VT_rep, FT_rep, rep, face_parent = repair_illegal_charts(
            V, VT, F, FT, greedy_max_faces=repair_greedy_max_faces, return_lineage=True)
    else:
        VT_rep, FT_rep, rep = repair_illegal_charts(V, VT, F, FT,
                                                    greedy_max_faces=repair_greedy_max_faces)
    log['repair'] = rep
    log['legalize'] = dict(charts_in=rep['charts_in'], good=rep['charts_in'] - rep['bad_in'],
                           bad_parents=rep['bad_in'], bad_faces=rep['bad_faces_in'],
                           subcharts=rep['subcharts'], charts_after_split=rep['charts_out'],
                           split=rep['split'])
    if merge_same_parent_charts:
        from uv import uv_merge_engine as _merge_engine
        _groups = inj.chart_groups_from_corners(F, FT_rep, list(range(len(F))))
        _parents = _merge_engine.chart_parents_from_lineage(_groups, face_parent)
        VT_rep, FT_rep, _groups_m, _mlog = _merge_engine.merge_atlas_charts(
            V, VT_rep, F, FT_rep, groups=_groups, parents=_parents,
            thresholds=merge_thresholds, check_cross_overlap=merge_check_cross_overlap,
            max_merges=merge_max_merges, verbose=merge_verbose)
        log['merge'] = dict(merges=_mlog['merges'], attempts=_mlog['attempts'],
                            rejects=_mlog['rejects'], by_reject=_mlog['by_reject'],
                            before_charts=_mlog['before_charts'],
                            after_charts=_mlog['after_charts'],
                            elapsed_s=_mlog['elapsed_s'])
        log['legalize']['charts_after_merge'] = _mlog['after_charts']
    V, VT, F, FT = align_vertices_by_vt(V, VT_rep, F, FT_rep)
    stage_elapsed['repair_and_merge'] = round(time.time() - stage_t0, 2); stage_t0 = time.time()

    # 2) seam-split V/VT so packer sees independent charts
    chart_faces = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    Vn, VTn, Fn, FTn, _fcid = split_charts_to_seams(V, VT, F, FT, chart_faces)
    # 拆缝后每个 chart 的 (v,t) 命名空间互相独立，分组结果就是 chart_faces 本身，不必再跑一遍构图（~0.24s）
    log['prepack'] = dict(V=len(Vn), VT=len(VTn), charts=len(chart_faces))
    stage_elapsed['prepack'] = round(time.time() - stage_t0, 2); stage_t0 = time.time()

    # 3) xatlas native pack existing UVs (no re-unwrap)
    pk = xatlas_pack_existing(Vn, VTn, Fn, FTn, padding=padding, resolution=resolution,
                              brute_force=brute_force, rotate_charts=rotate_charts,
                              rotate_charts_to_axis=rotate_charts_to_axis)
    V2, VT2, F2, FT2 = pk['V'], pk['VT'], pk['F'], pk['FT']
    log['xatlas_pack'] = pk['meta']
    stage_elapsed['xatlas_pack'] = round(time.time() - stage_t0, 2); stage_t0 = time.time()

    # 4) whole-negative charts mirrored by xatlas -> mirror back inside own bbox
    VT2, mirrored = canonicalize_whole_negative_charts(V2, VT2, F2, FT2)
    log['mirrored_charts'] = len(mirrored)
    stage_elapsed['mirror'] = round(time.time() - stage_t0, 2); stage_t0 = time.time()

    # 5) residual cross-chart overlaps -> lossless relocate first, shrink only if needed
    if relocate_scale_search:
        # 紧排 atlas 常nearly无空隙：整图等比缩放逐档放大空隙，全部碰撞对都能无损平移后再收工，
        # 避免个别 chart 被单独缩小造成局部纹素密度跳变（等比缩放对所有 chart 一致）。
        rel_stats = {}
        VT2, fixes, used_scale = relocate_with_uniform_scale_search(
            V2, VT2, F2, FT2, scales=relocate_scale_search, grid_res=resolution,
            pad_px=padding, max_iters=max_iters,
            shrink_area_limit=relocate_shrink_area_limit,
            small_fix_tol=relocate_small_fix_tol, stats=rel_stats)
        log['relocate_scale_search'] = dict(used_scale=used_scale,
                                            tried=list(relocate_scale_search),
                                            shrink_area_limit=relocate_shrink_area_limit,
                                            small_fix_tol=relocate_small_fix_tol,
                                            branch_stats=rel_stats)
    else:
        VT2, fixes = relocate_cross_uv_overlaps(V2, VT2, F2, FT2, grid_res=resolution, pad_px=padding,
                                                max_iters=max_iters)
    log['cross_overlap_fixes'] = dict(n=len(fixes),
                                      actions=dict(collections.Counter(f.get('action', 'shrink') for f in fixes)),
                                      factors=dict(collections.Counter(str(round(f['factor'], 3)) for f in fixes)),
                                      detail=fixes)
    stage_elapsed['relocate'] = round(time.time() - stage_t0, 2); stage_t0 = time.time()

    # 6) append missing 3D zero-area faces, then fill all zero-UV faces into free gaps / strip fallback
    if zero3:
        V2, VT2, F2, FT2 = append_zero_area_triangles(V2, VT2, F2, FT2, ref_V, zero3)
    dropped = find_zero_uv_faces(VT2, F2, FT2)
    try:
        VT2, FT2, fillmeta = fill_zero_uv_faces_free(
            VT2, F2, FT2, dropped, grid_res=fill_grid_res, pad_px=fill_pad_px,
            tri_half=tri_half, tri_h=tri_h)
    except Exception as e:
        log['fill_free_error'] = '%s: %s' % (type(e).__name__, e)
        VT2, FT2, fillmeta = fill_zero_uv_faces(VT2, F2, FT2, dropped, reserve_w=0.014, pad=0.0008,
                                                tri_half=tri_half, tri_h=tri_h)
        log['fill_fallback'] = dict(method='strip_rescale', reserve_w=0.014, scale=fillmeta.get('scale', 0.986))
    log['fill'] = dict(dropped_and_zero3=len(dropped), zero3_appended=len(zero3), **fillmeta)
    FT2 = _ft_copy_object_array(FT2)
    stage_elapsed['fill'] = round(time.time() - stage_t0, 2); stage_t0 = time.time()

    # 7) post-pack closed-loop convergence + final exact audit gate (never silently write illegal UVs)
    VT2, FT2, post = converge_atlas_legality(
        V2, VT2, F2, FT2, grid_res=resolution, pad_px=padding,
        max_iters=max_iters, max_rounds=postpack_max_rounds, include_pairs=include_pairs)
    stage_elapsed['postpack_converge'] = round(time.time() - stage_t0, 2)
    log['stage_elapsed_s'] = stage_elapsed
    R = post['final_audit']
    log['postpack_repair'] = {k: v for k, v in post.items() if k != 'final_audit'}
    log['final_audit'] = R
    log['geometry'] = dict(F=len(F2), base_F=base_F, zero3_appended=len(zero3),
                           V=len(V2), VT=len(VT2))
    final_audit_gate(R, allow_illegal=not bool(strict_final_audit))
    return dict(V=V2, VT=VT2, F=F2, FT=FT2, log=log)
