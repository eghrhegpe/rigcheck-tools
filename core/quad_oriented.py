# -*- coding: utf-8 -*-
"""四边面「有向 scaled Jacobian」原语：参考方向来自**被测面之外**（纯 numpy，零 bpy）。

## 为什么另起一件，而不是修 `quadq.quad_fields`

`quadq.quad_fields` 的 sj 是 `(cross(e_next, e_prev) · Nf) / (|e_next||e_prev|)`，其中 `Nf`
是**这张四边形自己的 Newell 法向**。面一折叠，Newell 法向跟着翻，分子分母同时变号，
负值就消失了——这不是阈值问题，是**测量坐标系跟着缺陷一起翻转**。

2026-12-15 决定（ADR-017）：由被测元素自身推导出的方向参考，不得用于独立证明该元素发生倒置。
所以旧口径保留为历史读数（`quadq` 不动，报告里叫 `scaled_jacobian_legacy`），新口径单独实现：

    1. 先按共享边把整件**朝向传播一致**（同一件内相邻面沿共享边反向行走）；
    2. 闭合件用**有向体积**定整体内外（体积 >0 为外法向），开口件不给整体符号；
    3. 每个面的参考法向 = **2 环邻域**（不含自己）的面积加权有向法向之和；
    4. 参数域 5 个采样点（四角 + 中心）上算 `dot(cross(du,dv), n_ref)/(|du||dv|)`。

**参考方向不可信时返回 `UNVERIFIED`，绝不退回 Newell 法向**——退回就等于把循环论证藏起来。
不可信有三种：环内面数 < 3、环内法向一致性 < 0.5、朝向传播冲突（非流形/不可定向件）。

## 与旧口径的关系

- 旧 `flipped`（`quadq` sj<0）＝ 历史读数，**欠计**（实测 v1–v4 只有 11–31 张）。
- 新 `negative_samples` ＝ 在独立参考方向下的负采样点计数，通常更大；大多少要逐面看落在哪
  （折叠带 / 接缝 / 部件边界），不能只看总数。
- 两者都**只是测量**，不构成验收裁决（3A 只修测量，3B 才谈硬闸）。
"""
from __future__ import annotations

from collections import defaultdict

import numpy as np

AGREE_MIN = 0.5      # 2 环内法向一致性下限（|ΣA| / Σ|A|）
MIN_RING = 3         # 环内至少这么多张邻面，否则参考方向不可信
DEFAULT_RING = 2
SAMPLES = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0), (0.5, 0.5))

# ---- 3A-v2 测量契约（2026-12-15）----
# 5 点采样把四个**角点**当样本，而角点正是双线性导数的单向端点：斜四边形在角上
# cross(du,dv) 会翻号，实测「5–50% 局部折叠」桶里 88% 在 9 点内点采样下归零
# （四版 2,615/1,687/2,327/2,486 → 312/163/200/241）。所以口径定死：
#   · 读数用 3×3 高斯**内点**（`*_g9`），5 点值保留为 `*_p5` 只作历史对照；
#   · 百分位按采样格面积加权（小碎块不许和大面同权）；
#   · 参考方向四角一致性单独成字段（`corner_antiparallel` / `reference_class`）。
MEASUREMENT_CONTRACT = "g9-area-weighted/2026-12-15"
_G = 0.5 + 0.5 * float(np.sqrt(3.0 / 5.0))
SAMPLES_G9 = tuple((u, v) for v in (0.5 - _G, 0.5, _G) for u in (0.5 - _G, 0.5, _G))

REF_CONSISTENT = "consistent"          # k=0：四角参考与面同向
REF_MINOR = "minor_conflict"           # k=1：单角反向
REF_CROSSES_FOLD = "crosses_fold"      # k=2：骑折缝 —— 强判据的典型假报来源
REF_MAJOR = "major_conflict"           # k=3：三角反向
REF_INVERTED = "inverted_candidate"    # k=4：四角全反向 —— 倒置候选，仍需独立证据

REASON_RING = 1                        # 邻面不足
REASON_CANCEL = 2                      # 法向相消
REASON_NONMANIFOLD = 3                 # 碰非流形边
REASON_CROSSES_FOLD = 4                # REFERENCE_CROSSES_FOLD（k=2）
REASON_MIXED = 5                       # 参考局部不一致（k=1 或 3）


def _newell_area(P):
    """单个多边形的面积向量（Newell）。P: (k,3) → (3,)。"""
    nxt = np.roll(P, -1, axis=0)
    return np.cross(P, nxt).sum(axis=0) * 0.5


def _edge_dir(poly, edge):
    """边 `edge=(a,b)` 在该多边形里的行走方向：返回 (a,b) 或 (b,a)。"""
    k = len(poly)
    for i in range(k):
        u, v = int(poly[i]), int(poly[(i + 1) % k])
        if (u, v) == edge or (v, u) == edge:
            return (u, v)
    return None


def _build_edge_map(faces):
    """边→面映射 + 面邻接；只有恰 2 面共享的边参与朝向传播与参考环。"""
    e2f = defaultdict(list)
    for fi, f in enumerate(faces):
        k = len(f)
        for i in range(k):
            a, b = f[i], f[(i + 1) % k]
            e2f[(a, b) if a < b else (b, a)].append(fi)
    adj = [[] for _ in range(len(faces))]
    boundary_edges = nm_edges = 0
    for e, fs in e2f.items():
        if len(fs) == 2:
            adj[fs[0]].append((fs[1], e))
            adj[fs[1]].append((fs[0], e))
        elif len(fs) == 1:
            boundary_edges += 1
        else:
            nm_edges += 1
    return e2f, adj, boundary_edges, nm_edges


def _propagate_orientation(faces, adj):
    """按共享边反向行走传播绕向；返回 (flip, comp, conflicts, cid)。"""
    nf = len(faces)
    flip = np.zeros(nf, dtype=bool)
    seen = np.zeros(nf, dtype=bool)
    comp = np.full(nf, -1, dtype=np.int64)
    conflicts = 0
    cid = 0
    for s in range(nf):
        if seen[s]:
            continue
        seen[s] = True
        comp[s] = cid
        stack = [s]
        while stack:
            f = stack.pop()
            for g, e in adj[f]:
                d1 = _edge_dir(faces[f], e)
                d2 = _edge_dir(faces[g], e)
                if d1 is None or d2 is None:
                    continue
                need = (d1 == d2)                 # 同向 → 邻面要翻
                want = bool(flip[f] ^ need)
                if seen[g]:
                    if bool(flip[g]) != want:
                        conflicts += 1
                else:
                    flip[g] = want
                    seen[g] = True
                    comp[g] = cid
                    stack.append(g)
        cid += 1
    return flip, comp, conflicts, cid


def _resolve_components(V, faces, flip, A, e2f, comp, cid):
    """闭合组件用有向体积定整体朝向（朝内则整件翻转）；返回 (closed, inverted) 字典。"""
    open_comps = set()
    for e, fs in e2f.items():
        if len(fs) != 2:
            open_comps.add(comp[fs[0]])
    comp_inverted = {}
    comp_closed = {}
    for c in range(cid):
        idx = np.where(comp == c)[0]
        closed = c not in open_comps
        comp_closed[int(c)] = bool(closed)
        if closed and idx.size:
            # 有向体积：Σ dot(重心, 面积向量)/3，>0 表示外法向朝外
            cent = np.array([V[faces[fi]].mean(axis=0) for fi in idx])
            vol = float((np.einsum("ij,ij->i", cent, A[idx]).sum()) / 3.0)
            comp_inverted[int(c)] = bool(vol < 0)
            if vol < 0:                      # 整件朝内：翻转全部，使参考方向朝外
                flip[idx] = ~flip[idx]
                A[idx] = -A[idx]
        else:
            comp_inverted[int(c)] = None     # 开口件：整体方向无定义
    return comp_closed, comp_inverted


def _double_layer_faces(faces, A, Anorm):
    """同一顶点挂正反两层（dot<−0.7）且命中 ≥2 角的面 → 标记为双层面。"""
    nf = len(faces)
    unit_n = np.zeros((nf, 3))
    for fi in range(nf):
        m = Anorm[fi]
        if m > 1e-12:
            unit_n[fi] = A[fi] / m
    vfaces = defaultdict(list)
    for fi, f in enumerate(faces):
        for vi in set(f):
            vfaces[vi].append(fi)
    double_layer = np.zeros(nf, dtype=bool)
    for fi, f in enumerate(faces):
        if Anorm[fi] <= 1e-12:
            continue
        hits = 0
        for vi in set(f):
            others = [g for g in vfaces[vi] if g != fi]
            if others and float((unit_n[others] @ unit_n[fi]).min()) < -0.7:
                hits += 1
        double_layer[fi] = hits >= 2
    return double_layer


def _nonmanifold_faces(e2f, nf):
    """碰到 >2 面共享边的面（环境朝向未定义，参考一律不可信）。"""
    nm_faces = np.zeros(nf, dtype=bool)
    for e, fs in e2f.items():
        if len(fs) > 2:
            for fi in fs:
                nm_faces[fi] = True
    return nm_faces


def _compute_reference(V, faces, A, Anorm, nm_faces):
    """逐角参考法向、可信度分级与原因码。

    返回 (ref, anti, ref_class, agree, ring_n, valid, trust, reason, corner_ref)。
    为什么不用「环内面法向求和」：闭合凸面（立方体）上，除自己之外的面法向和恰好等于
    −A_i（闭合面 ΣA=0），参考方向直接反号，整件被误判成倒置（构造样本踩过）。
    逐顶点法向是局部的、不会整面闭合相消；立方体角点给出 45° 方向（sj=0.707>0），
    折叠面给出邻域方向（负值被抓到），两类形状符号都对。
    面级「四角参考的均值」在对称形状上会相消（立方体一面四角恰好抵消），所以：
      · 角点采样各用自己的角点参考；
      · 中心采样用四角均值，均值相消时**跳过该样本**（记 NaN），不拿自己的法向补位。
    """
    nf = len(faces)
    vsum = np.zeros((V.shape[0], 3))
    vabs = np.zeros(V.shape[0])
    vcnt = np.zeros(V.shape[0], dtype=np.int64)
    for fi, f in enumerate(faces):
        for vi in f:
            vsum[vi] += A[fi]
            vabs[vi] += Anorm[fi]
            vcnt[vi] += 1

    ref = np.zeros((nf, 3))
    anti = np.full(nf, -1, dtype=np.int64)     # 四角参考中与面反向的角数
    ref_class = np.array([""] * nf, dtype=object)
    agree = np.zeros(nf)
    ring_n = np.zeros(nf, dtype=np.int64)
    valid = np.zeros(nf, dtype=bool)      # 「旧 5 点口径可采样」——只为历史对照保留
    trust = np.zeros(nf, dtype=bool)      # 「参考方向可用于强判据」——契约口径的门
    reason = np.zeros(nf, dtype=np.int64)     # 1=邻面不足 2=法向相消 3=碰非流形边
    corner_ref = {}

    def _corner(vi, fi):
        """该顶点「除 fi 之外」的单位法向；不可用返回 None。"""
        if vcnt[vi] < 2:
            return None
        raw = vsum[vi] - A[fi]
        tot = vabs[vi] - Anorm[fi]
        mag = float(np.linalg.norm(raw))
        if tot <= 1e-12 or mag <= 1e-12:
            return None
        return raw / mag, mag / tot

    for fi, f in enumerate(faces):
        if nm_faces[fi]:
            reason[fi] = 3
            continue
        got = {}
        for vi in f:
            c = _corner(vi, fi)
            if c is not None:
                got[vi] = c
        ring_n[fi] = len(got)
        if len(got) < 3:
            reason[fi] = 1
            continue
        agree[fi] = float(min(v[1] for v in got.values()))
        if agree[fi] < AGREE_MIN:
            reason[fi] = 2
            continue
        corner_ref[fi] = {vi: v[0] for vi, v in got.items()}
        m = sum(corner_ref[fi].values())
        mnorm = float(np.linalg.norm(m))
        if mnorm > 1e-12:
            ref[fi] = m / mnorm

        # ---- 四角一致性（3A-v2）：参考平均掉不了「跨折缝」----
        #
        # 角点参考是**同顶点扇区**的面积和。扇区跨度 >90° 时（锐折、薄边），参考会指到
        # 折缝另一侧，于是四角里恰好一半与面反向（k=2）——四版「负面积≥50%」有 85–90%
        # 出自这一类，而它们的 1 环最大二面角 p50≈115–124°、100% 凸：几何没翻。
        # k 就是这件事的读数，所以按 k 分级，不把 k∈{1,2,3} 当可用参考。
        An = Anorm[fi]
        if An > 1e-12:
            own = A[fi] / An
            k = sum(1 for u in corner_ref[fi].values() if float(np.dot(u, own)) < 0.0)
        else:
            k = -1
        anti[fi] = k
        valid[fi] = True                      # 5 点历史口径照算，读法不同
        if k == 0:
            ref_class[fi] = REF_CONSISTENT
            trust[fi] = True
        elif k == 4:
            ref_class[fi] = REF_INVERTED      # 倒置候选：读数照给，但不据此裁决
            trust[fi] = True
        elif k == 2:
            ref_class[fi] = REF_CROSSES_FOLD
            reason[fi] = REASON_CROSSES_FOLD
        else:
            ref_class[fi] = REF_MINOR if k == 1 else REF_MAJOR
            reason[fi] = REASON_MIXED
    return ref, anti, ref_class, agree, ring_n, valid, trust, reason, corner_ref


def _quad_partials(p00, p10, p11, p01, u, v):
    """双线性面在参数 (u,v) 的两个偏导与面积微元分母。"""
    du = (1.0 - v) * (p10 - p00) + v * (p11 - p01)
    dv = (1.0 - u) * (p01 - p00) + u * (p11 - p10)
    den = float(np.linalg.norm(du) * np.linalg.norm(dv))
    return du, dv, den


def _sample_quad_legacy(p00, p10, p11, p01, poly, cref, ref_vec):
    """历史 5 点口径（四角各用角点参考 + 中心用四角均值），返回 [(sj, 权重)]。"""
    samp = []
    for k, (u, v) in enumerate(SAMPLES):
        du, dv, den = _quad_partials(p00, p10, p11, p01, u, v)
        if den <= 1e-30:
            continue
        if k < 4:
            n_ref = cref.get(poly[k])
            if n_ref is None:
                continue
        else:
            if float(np.linalg.norm(ref_vec)) <= 1e-12:
                continue             # 四角均值相消：不拿自身法向补位
            n_ref = ref_vec
        sj = float(np.dot(np.cross(du, dv), n_ref) / den)
        samp.append((sj, den / 4.0))  # 采样格面积权重
    return samp


def _sample_quad_g9(p00, p10, p11, p01, ref_vec):
    """契约口径：3×3 高斯内点，统一用四角均值参考；返回 (vals, wts)。"""
    vals, wts = [], []
    for u, v in SAMPLES_G9:
        du, dv, den = _quad_partials(p00, p10, p11, p01, u, v)
        if den <= 1e-30:
            continue
        vals.append(float(np.dot(np.cross(du, dv), ref_vec) / den))
        wts.append(den / 4.0)
    return vals, wts


def _sample_quads(V, faces, flip, valid, trust, ref, corner_ref):
    """逐四边面采样（历史 5 点 + g9 契约）；返回各读数数组与汇总样本。"""
    qidx = [fi for fi, f in enumerate(faces) if len(f) == 4]
    quad_id = np.array(qidx, dtype=np.int64)
    sj_min = np.full(len(qidx), np.nan)
    neg_cnt = np.zeros(len(qidx), dtype=np.int64)
    # 面积口径：单点 −0.99 可能只是 0.008 m 小面的数值噪声；FEM 里判「倒置元素」看的是
    # 元素上 Jacobian 的**符号分布**，不是某一点的最小值。所以再给两个面积加权读数。
    neg_area_ratio = np.full(len(qidx), np.nan)
    sj_area_mean = np.full(len(qidx), np.nan)
    nar_p5 = np.full(len(qidx), np.nan)
    sjmin_p5 = np.full(len(qidx), np.nan)
    neg_p5 = np.zeros(len(qidx), dtype=np.int64)
    nar_g9 = np.full(len(qidx), np.nan)
    sjmin_g9 = np.full(len(qidx), np.nan)
    all_vals = []
    all_pairs = []
    for j, fi in enumerate(qidx):
        if not valid[fi]:
            continue
        poly = faces[fi]
        if flip[fi]:
            # 绕向错误已被朝向传播纠正：采样用**纠正后**的绕向，否则「绕向反了」会被算成
            # 「几何倒置」（实测单面反绕 sj_min=−1）。绕向错误由 `winding_flipped_faces` 单列。
            poly = [poly[0], poly[3], poly[2], poly[1]]
        p00, p10, p11, p01 = V[poly]
        samp = _sample_quad_legacy(p00, p10, p11, p01, poly, corner_ref[fi], ref[fi])
        if samp:
            vals = np.array([x[0] for x in samp], dtype=float)
            wts = np.array([x[1] for x in samp], dtype=float)
            sj_min[j] = float(vals.min())
            sjmin_p5[j] = float(vals.min())
            neg_cnt[j] = int((vals <= 0).sum())
            neg_p5[j] = int((vals <= 0).sum())
            all_vals.append(vals)
            tot = float(wts.sum())
            if tot > 0:
                sj_area_mean[j] = float((vals * wts).sum() / tot)
                nar_p5[j] = float(wts[vals <= 0].sum() / tot)
                neg_area_ratio[j] = nar_p5[j]

        # ---- 契约口径：3×3 高斯内点 ----
        if trust[fi] and float(np.linalg.norm(ref[fi])) > 1e-12:
            vals9, wts9 = _sample_quad_g9(p00, p10, p11, p01, ref[fi])
            if vals9:
                v9 = np.array(vals9)
                w9 = np.array(wts9)
                sjmin_g9[j] = float(v9.min())
                if float(w9.sum()) > 0:
                    nar_g9[j] = float(w9[v9 <= 0].sum() / w9.sum())
                all_pairs.append((v9, w9))
    return (qidx, quad_id, sj_min, neg_cnt, neg_area_ratio, sj_area_mean,
            nar_p5, sjmin_p5, neg_p5, nar_g9, sjmin_g9, all_vals, all_pairs)


def _weighted_p1(all_pairs):
    """g9 样本按面积权重求 1% 分位；无样本返回 None。"""
    if not all_pairs:
        return None
    vv = np.concatenate([a for a, _ in all_pairs])
    ww = np.concatenate([b for _, b in all_pairs])
    order = np.argsort(vv)
    cw = np.cumsum(ww[order]) / float(ww.sum())
    return float(vv[order][int(np.searchsorted(cw, 0.01))]) if ww.sum() > 0 else None


def analyze(V, faces, ring=DEFAULT_RING):
    """→ dict：朝向传播、组件符号、参考方向可信度、逐四边面有向 sj 采样。

    `V` 为 (nv,3) 坐标，`faces` 为 0-based 多边形索引列表（可混三角/四边）。
    """
    V = np.asarray(V, dtype=float)
    faces = [[int(i) for i in f] for f in faces]
    nf = len(faces)

    # ---- 边 → 面、朝向传播 ----
    e2f, adj, boundary_edges, nm_edges = _build_edge_map(faces)
    flip, comp, conflicts, cid = _propagate_orientation(faces, adj)

    A = np.zeros((nf, 3))
    for fi, f in enumerate(faces):
        A[fi] = _newell_area(V[f]) * (-1.0 if flip[fi] else 1.0)

    # ---- 组件：闭合判定 + 有向体积定整体符号 ----
    comp_closed, comp_inverted = _resolve_components(V, faces, flip, A, e2f, comp, cid)

    # ---- 参考方向：逐顶点「除自己以外」的有向面积和（角点法向） ----
    nm_faces = _nonmanifold_faces(e2f, nf)
    Anorm = np.linalg.norm(A, axis=1)
    double_layer = _double_layer_faces(faces, A, Anorm)
    (ref, anti, ref_class, agree, ring_n, valid, trust,
     reason, corner_ref) = _compute_reference(V, faces, A, Anorm, nm_faces)

    # ---- 逐四边面采样 ----
    (qidx, quad_id, sj_min, neg_cnt, neg_area_ratio, sj_area_mean,
     nar_p5, sjmin_p5, neg_p5, nar_g9, sjmin_g9,
     all_vals, all_pairs) = _sample_quads(V, faces, flip, valid, trust, ref, corner_ref)

    pop = np.concatenate(all_vals) if all_vals else np.zeros(0)
    p1_g9 = _weighted_p1(all_pairs)
    return {
        "faces": nf, "quads": len(qidx), "quad_face_ids": quad_id,
        "flip": flip, "winding_flipped_faces": int(flip.sum()),
        "component": comp, "components": int(cid),
        "component_closed": comp_closed, "component_inverted": comp_inverted,
        "orientation_conflicts": int(conflicts),
        "nonmanifold_edges": int(nm_edges), "boundary_edges": int(boundary_edges),
        "reference_valid": trust, "legacy_samplable": valid, "reference_reason": reason,
        "double_layer": double_layer,
        "ring_faces": ring_n, "agreement": agree,
        "ref_normal": ref,
        "measurement_contract": MEASUREMENT_CONTRACT,
        # 契约口径（g9）：报告主读数用这三个
        "neg_area_ratio_g9": nar_g9, "sj_min_g9": sjmin_g9,
        "sample_p1_g9_area_weighted": p1_g9,
        # 历史 5 点口径：只作对照，不许和 g9 混着报
        "sj_min": sj_min, "negative_samples_per_quad": neg_cnt,
        "neg_area_ratio": nar_p5, "sj_area_mean": sj_area_mean,
        "sj_min_p5": sjmin_p5, "negative_samples_p5": neg_p5,
        "neg_area_ratio_p5": nar_p5,
        "sample_population": pop,
        "sample_p1": float(np.percentile(pop, 1)) if pop.size else None,
        # 参考方向可信度分级（3A-v2）
        "corner_antiparallel": anti, "reference_class": ref_class,
        "inversion_candidate": anti == 4,
        "unverified_reason4_crosses_fold": int((reason == REASON_CROSSES_FOLD).sum()),
        "unverified_reason5_mixed": int((reason == REASON_MIXED).sum()),
    }