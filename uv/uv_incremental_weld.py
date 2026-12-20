# -*- coding: utf-8 -*-
"""uv_incremental_weld.py — 保留合法 UV 初值的增量式切口缝合求解器（纯 Python/numpy/scipy）。

目标：在不破坏已有合法布局的前提下，沿显式切口把两侧 UV 角点连续拉近并在最终真正合并，
每一步只接受「无翻转、无三角面重叠、畸变不退化」的候选；局部区域不够大时自动扩大。

不重复造合法性判据：翻转/重叠/退化统一复用 `uv_injectivity.audit_faces`。
核心接口：
  resolve_corner_pairs(F, FT, cut_edges)        # 3D 切口边 → (顶点, vt_a, vt_b) 角点对
  simulate_weld_topology(F, FT, pairs)          # 焊接前拓扑检查（退化/非流形/边界环/欧拉数）
  region_geodesic_rings(F, FT, seeds, rings)    # 沿 UV 角点边取 k-ring 可动区
  incremental_seam_weld(V, VT, F, FT, pairs, ...) → dict(status, VT, FT, report)

status: WELDED / LEGAL_UNCHANGED / REJECT_TOPOLOGY / REJECT_ORIGINAL_INVALID
        / REJECT_FLIP / REJECT_OVERLAP / REJECT_DISTORTION
"""
from __future__ import annotations

import collections
import math
import os
import sys
from dataclasses import dataclass

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_REPO = os.path.dirname(_HERE)
for _p in (_REPO, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from uv import uv_injectivity as _inj  # noqa: E402


# ---------------------------------------------------------------------------
# 角点对 / 拓扑
# ---------------------------------------------------------------------------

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
    par = list(range(n))

    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[rb] = ra

    return find, union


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
    find, union = _union_find(n_vt)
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


# ---------------------------------------------------------------------------
# 区域 / 畸变 / 合法性
# ---------------------------------------------------------------------------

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


def _search_legal_alpha(V, uv, F, FT, all_faces, apply_fn, max_alpha_steps,
                        refine=True):
    """在 [0,1] 上搜索最大的合法插值步长。

    refine=True 时先试满步，再在 [0,1] 二分上界，找到 0.5~1 之间更接近
    合法边界的步长；refine=False 保留旧的 1, 1/2, 1/4... 粗步长作为独立备选。
    所有试验仍走同一 _legal_on_faces 审计；找不到合法正步长返回 (0, None, None)。
    """
    steps = max(1, int(max_alpha_steps))
    cand = apply_fn(1.0)
    ok, info = _legal_on_faces(V, cand, F, FT, all_faces)
    if ok:
        return 1.0, cand, info
    if not refine:
        alpha = 0.5
        for _ in range(steps - 1):
            cand = apply_fn(alpha)
            ok, info = _legal_on_faces(V, cand, F, FT, all_faces)
            if ok:
                return alpha, cand, info
            alpha *= 0.5
        return 0.0, None, None
    lo, hi = 0.0, 1.0
    best_a, best_uv, best_info = 0.0, None, None
    for _ in range(steps - 1):
        alpha = 0.5 * (lo + hi)
        if alpha <= 1e-12:
            break
        cand = apply_fn(alpha)
        ok, info = _legal_on_faces(V, cand, F, FT, all_faces)
        if ok:
            lo = alpha
            best_a, best_uv, best_info = alpha, cand, info
        else:
            hi = alpha
        if hi - lo <= 1e-7:
            break
    return best_a, best_uv, best_info


def _fit_component_pair(V, uv, F, FT, vts_a, vts_b, cross_pairs, all_pairs,
                        all_faces, max_alpha_steps, group_info, full_step_only=False,
                        alpha_refine=True):
    gap_before = round(seam_uv_gap(uv, all_pairs), 8)
    ginfo = dict(group_info)
    P = np.array([uv[a] for a, _b in cross_pairs], float)  # 目标（岛 A）
    Q = np.array([uv[b] for _a, b in cross_pairs], float)  # 待移（岛 B）
    pc, qc = P.mean(axis=0), Q.mean(axis=0)
    Pa, Qa = P - pc, Q - qc
    cross = float(np.sum(Qa[:, 0] * Pa[:, 1] - Qa[:, 1] * Pa[:, 0]))
    dot = float(np.sum(Qa[:, 0] * Pa[:, 0] + Qa[:, 1] * Pa[:, 1]))
    theta = math.atan2(cross, dot)
    ginfo["rotation_deg"] = round(math.degrees(theta), 6)
    ginfo["gap_before"] = round(gap_before, 8)
    if abs(theta) <= 1e-12 and float(np.linalg.norm(pc - qc)) <= 1e-12:
        ginfo["gap_after"] = ginfo["gap_before"]
        return uv.copy(), ginfo
    # 两个孤立岛只决定「相对刚体变换」；变换整体落在哪个位置上是自由的。
    # 依次尝试：只移 B 到 A（s=0）、只移 A 到 B（s=1）、两边各让一半（s=0.5）。
    # 布局很满时，某一侧目标位置可能压到第三个岛，换一种分配即可保持接缝贴合且不重叠。
    if abs(theta) > 1e-12:
        cth, sth = math.cos(theta), math.sin(theta)
        Rfull = np.array([[cth, -sth], [sth, cth]], float)
        try:
            center = np.linalg.solve(np.eye(2) - Rfull, pc - Rfull @ qc)
        except Exception:
            center = 0.5 * (pc + qc)
    else:
        center = None
    translation = pc - qc

    def _apply_split(split, alpha):
        cand = uv.copy()
        if center is None:
            cand[vts_b] += (1.0 - split) * alpha * translation
            cand[vts_a] -= split * alpha * translation
            return cand
        for vts, ang in (((vts_b, (1.0 - split) * alpha * theta)),
                         ((vts_a, -split * alpha * theta))):
            if abs(ang) <= 1e-15:
                continue
            ca, sa = math.cos(ang), math.sin(ang)
            Rm = np.array([[ca, -sa], [sa, ca]], float)
            cand[vts] = (uv[vts] - center) @ Rm.T + center
        return cand

    best_cand = None
    best_ginfo = None
    for split in (0.0, 1.0, 0.5):
        if full_step_only:
            a, cand, finfo = _search_legal_alpha(
                V, uv, F, FT, all_faces,
                lambda alpha, sp=split: _apply_split(sp, alpha), 1, refine=alpha_refine)
        else:
            a, cand, finfo = _search_legal_alpha(
                V, uv, F, FT, all_faces,
                lambda alpha, sp=split: _apply_split(sp, alpha), max_alpha_steps,
                refine=alpha_refine)
        if a > 0.0:
            gap_after = round(seam_uv_gap(cand, all_pairs), 8)
            if best_ginfo is None or a > best_ginfo["accepted_alpha"]:
                best_cand = cand
                best_ginfo = dict(ginfo)
                best_ginfo.update({"accepted_alpha": float(a),
                                   "placement_split": float(split),
                                   "audit": finfo, "gap_after": gap_after})
            if a >= 1.0:
                ginfo.update(best_ginfo)
                return cand, ginfo
    if best_cand is not None:
        ginfo.update(best_ginfo)
        return best_cand, ginfo
    ginfo["gap_after"] = ginfo["gap_before"]
    ginfo["audit"] = {"rejected": True}
    return None, ginfo


def _align_component_group(V, uv, F, FT, comp, groups, pairs2, group_comps,
                           all_faces, max_alpha_steps, alpha_refine=True):
    """对单个接缝组做刚体预对齐；两分量用 Procrustes 旋转+平移，多分量用平移最小二乘。"""
    gset = set(group_comps)
    grp_pairs = [(a, b) for a, b in pairs2
                 if comp[a] in gset and comp[b] in gset and comp[a] != comp[b]]
    ginfo = {"components": list(group_comps), "accepted_alpha": 0.0}
    if not grp_pairs:
        return None, ginfo
    if len(group_comps) == 2:
        c_a, c_b = group_comps
        # 锚定先出现的面，而非较小的 vt 编号；同一网格重编号不应互换落位优先级。
        first = next(comp[t] for face in FT for t in face if comp[t] in gset)
        if first == c_b:
            c_a, c_b = c_b, c_a
        # 切口对按 vt 编号排序，方向可能交错。统一为 A→B，不能丢掉反向对。
        cross_pairs = [(a, b) if comp[a] == c_a else (b, a) for a, b in grp_pairs]
        best, info = _fit_component_pair(
            V, uv, F, FT, groups[c_a], groups[c_b], cross_pairs, grp_pairs,
            all_faces, max_alpha_steps, ginfo, alpha_refine=alpha_refine)
        # 三点近似刚体并不总有唯一可用落位。完整拟合撞到邻岛时，
        # 试有界的三个双点拟合；仍以全部接缝点的残差选取，不跳过整图审计。
        if len(cross_pairs) == 3 and info["accepted_alpha"] < 1.0:
            for drop in range(3):
                trial, trial_info = _fit_component_pair(
                    V, uv, F, FT, groups[c_a], groups[c_b],
                    cross_pairs[:drop] + cross_pairs[drop + 1:], grp_pairs,
                    all_faces, max_alpha_steps, ginfo, full_step_only=True,
                    alpha_refine=alpha_refine)
                if (trial_info["accepted_alpha"] == 1.0
                        and trial_info["gap_after"] < info["gap_after"]):
                    best, info = trial, trial_info
        return best, info
    # 多分量连通组：平移最小二乘，保持局部形状不变
    idx = {c: i for i, c in enumerate(group_comps)}
    k = len(group_comps)
    A = np.zeros((k, k), float)
    rhs = np.zeros((k, 2), float)
    lam = 1e-6
    for a, b in grp_pairs:
        ca, cb = comp[a], comp[b]
        ia, ib = idx[ca], idx[cb]
        A[ia, ia] += 1.0
        A[ib, ib] += 1.0
        A[ia, ib] -= 1.0
        A[ib, ia] -= 1.0
        d = uv[a] - uv[b]
        rhs[ia] -= d
        rhs[ib] += d
    A += np.eye(k) * lam
    try:
        t = np.linalg.solve(A, rhs)
    except Exception:
        t = np.linalg.lstsq(A, rhs, rcond=None)[0]
    ginfo["translation_max"] = float(np.max(np.abs(t))) if k else 0.0
    ginfo["gap_before"] = round(seam_uv_gap(uv, grp_pairs), 8)
    comp_vts = [groups[c] for c in group_comps]

    def _apply_group_translation(alpha):
        cand = uv.copy()
        for ci, vts in enumerate(comp_vts):
            cand[vts] += alpha * t[ci]
        return cand

    a, cand, finfo = _search_legal_alpha(
        V, uv, F, FT, all_faces, _apply_group_translation, max_alpha_steps,
        refine=alpha_refine)
    if a > 0.0:
        ginfo["accepted_alpha"] = float(a)
        ginfo["audit"] = finfo
        ginfo["gap_after"] = round(seam_uv_gap(cand, grp_pairs), 8)
        return cand, ginfo
    ginfo["gap_after"] = ginfo["gap_before"]
    ginfo["audit"] = {"rejected": True}
    return None, ginfo


def _snap_merge_seam_mode(uv, FT, pairs2, mode="mean"):
    """按指定代表坐标合并切口两侧 vt：mean/median/first/last。

    mean 保持两侧对称；first/last 保留某一侧角点原坐标，适用于极小三角形上
    平均位置刚好压翻另一侧的情况（最终合法性/畸变口径仍严格审计，不降低门槛）。
    """
    n = max(len(uv), max((max(p) for p in pairs2), default=0) + 1)
    find, union = _union_find(n)
    for a, b in pairs2:
        union(a, b)
    merged = np.asarray(uv, float).copy()
    groups = collections.defaultdict(list)
    for a, b in pairs2:
        groups[find(a)].extend([a, b])
    for root, vs in groups.items():
        uniq = sorted(set(vs))
        vals = merged[uniq]
        if mode == "mean":
            p = vals.mean(axis=0)
        elif mode == "median":
            p = np.median(vals, axis=0)
        elif mode == "first":
            p = vals[0]
        elif mode == "last":
            p = vals[-1]
        else:
            raise ValueError("unknown snap merge mode: %s" % (mode,))
        merged[uniq] = p
    new_FT = [[find(int(t)) for t in ft] for ft in FT]
    return merged, new_FT


def _snap_merge_seam(uv, FT, pairs2):
    """把切口两侧角点投影到同一平均 UV 坐标，并合并 VT 索引；用于刚体预对齐后的精确复核。"""
    return _snap_merge_seam_mode(uv, FT, pairs2, "mean")


def _repair_merged_seam_targets(cur_uv, rest_uv, pairs2, tris, overlap_fn=None,
                                 quality_fn=None):
    """逐接缝组选择目标坐标，消除精确合并后的小面积翻转。

    全局 mean/median/first/last 让所有接缝组共用同一种代表点规则；这里允许每个
    接缝组在其成员坐标/均值/中位数中独立选目标，用坐标下降最小化翻转三角形数
    与翻转幅度。结果仍由调用方走完整合法性+畸变审计，不改变验收门槛。
    """
    n = max(len(cur_uv), max((max(p) for p in pairs2), default=0) + 1)
    find, union = _union_find(n)
    for a, b in pairs2:
        union(a, b)
    grouped = collections.defaultdict(list)
    for a, b in pairs2:
        grouped[find(a)].extend([a, b])
    groups = []
    for vs in grouped.values():
        uniq = sorted(set(vs))
        if uniq:
            groups.append(uniq)
    if not groups:
        return cur_uv.copy(), {"groups": 0, "passes": 0}
    tri = np.asarray(tris, int)
    if tri.size:
        r0 = rest_uv[tri[:, 0]]
        r1 = rest_uv[tri[:, 1]]
        r2 = rest_uv[tri[:, 2]]
        rest_area = ((r1[:, 0] - r0[:, 0]) * (r2[:, 1] - r0[:, 1])
                     - (r1[:, 1] - r0[:, 1]) * (r2[:, 0] - r0[:, 0]))
    else:
        rest_area = np.zeros((0,), float)
    safe_rest = np.where(np.abs(rest_area) < 1e-16, 1.0, rest_area)

    def apply_targets(targets):
        uv = cur_uv.copy()
        for vs, p in zip(groups, targets):
            uv[vs] = p
        return uv

    def score_uv(uv, targets):
        if tri.size == 0:
            bad_count = 0
            bad_mag = 0.0
        else:
            p0 = uv[tri[:, 0]]
            p1 = uv[tri[:, 1]]
            p2 = uv[tri[:, 2]]
            area = ((p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1])
                    - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0]))
            ratio = area / safe_rest
            invalid = (ratio <= 1e-7) & (np.abs(rest_area) >= 1e-16)
            bad_count = int(invalid.sum())
            bad_mag = float(np.sum(np.clip(1e-5 - np.abs(ratio), 0.0, None)))
        overlap_count = int(overlap_fn(uv)) if overlap_fn is not None else 0
        # 次目标：在缺陷数相同的候选里优先选畸变预算比最低者；最后才用离均值的位移兜底。
        quality = float(quality_fn(uv)) if quality_fn is not None else 0.0
        tie = 0.0
        for vs, p in zip(groups, targets):
            mean_p = cur_uv[vs].mean(axis=0)
            tie += float(np.sum((p - mean_p) ** 2))
        return bad_count + overlap_count, bad_count, overlap_count, quality, bad_mag, tie

    group_candidates = []
    group_means = []
    for vs in groups:
        vals = cur_uv[vs]
        mean_p = vals.mean(axis=0)
        cands = [mean_p, np.median(vals, axis=0), vals[0], vals[-1]]
        for v in vals:
            cands.append(np.asarray(v, float))
        # 去重（1e-9 内视为同一点）；再在均值与结构性候选之间插入内部点，
        # 让坐标下降可以选到“不压翻且畸变更小”的中间落位，而非只有端点/均值。
        uniq_cands = []
        for p in cands:
            if not any(float(np.linalg.norm(p - q)) < 1e-9 for q in uniq_cands):
                uniq_cands.append(np.asarray(p, float))
        base_cands = list(uniq_cands[:5])
        for q in base_cands[1:]:
            for t in (0.25, 0.5, 0.75):
                p = mean_p + t * (q - mean_p)
                if not any(float(np.linalg.norm(p - r)) < 1e-9 for r in uniq_cands):
                    uniq_cands.append(np.asarray(p, float))
        group_candidates.append(uniq_cands)
        group_means.append(mean_p)

    starts = [
        list(group_means),
        [cur_uv[vs][0].copy() for vs in groups],
        [cur_uv[vs][-1].copy() for vs in groups],
    ]
    best_uv = None
    best_score = None
    total_passes = 0
    for targets in starts:
        targets = [np.asarray(p, float).copy() for p in targets]
        uv = apply_targets(targets)
        cur_score = score_uv(uv, targets)
        for _pass in range(4):
            total_passes += 1
            changed = False
            for gi, vs in enumerate(groups):
                for cand in group_candidates[gi]:
                    if float(np.linalg.norm(cand - targets[gi])) < 1e-9:
                        continue
                    old_p = targets[gi]
                    targets[gi] = cand
                    trial = apply_targets(targets)
                    sc = score_uv(trial, targets)
                    if sc < cur_score:
                        uv, cur_score = trial, sc
                        changed = True
                    else:
                        targets[gi] = old_p
            if not changed:
                break
        if best_score is None or cur_score < best_score:
            best_score = cur_score
            best_uv = uv.copy()
    return best_uv, {"groups": len(groups), "passes": total_passes,
                     "bad_triangles": int(best_score[1]) if best_score else None,
                     "overlap_pairs": int(best_score[2]) if best_score else None}


def rigid_prealign_uv(V, uv, F, FT, pairs, all_faces, max_alpha_steps=20,
                      alpha_refine=True):
    """按 UV 连通分量求最佳刚体预对齐，再进入合法/重叠审计。

    单接缝组：两分量用 2D Procrustes（只允许 det=+1 的旋转+平移，不缩放）；多分量用平移
    最小二乘。多接缝组（多个彼此不相连的切口/岛对）逐组独立做上述对齐，并逐组走全局合法性
    检查，避免把互不相关的旋转岛绑在同一个平移最小二乘里。任何 alpha 都非法则不采用。
    返回 (new_uv, info)。同一连通分量内的自切口不受影响（留给局部 ARAP）。
    """
    uv = np.asarray(uv, float)
    pairs2 = _pairs_vt(pairs)
    comp, groups = _vt_components(F, FT, len(uv))
    involved = sorted({comp[a] for a, b in pairs2 if comp[a] != comp[b]}
                      | {comp[b] for a, b in pairs2 if comp[a] != comp[b]})
    info = {"accepted_alpha": 0.0, "components": len(involved),
            "gap_before": round(seam_uv_gap(uv, pairs2), 8)}
    if not involved:
        info["gap_after"] = info["gap_before"]
        return uv.copy(), info
    seam_groups = _seam_component_groups(comp, pairs2)
    info["seam_groups"] = len(seam_groups)
    if len(seam_groups) > 1:
        work = uv.copy()
        group_infos = []
        any_accepted = False
        for grp in seam_groups:
            cand, ginfo = _align_component_group(
                V, work, F, FT, comp, groups, pairs2, grp, all_faces, max_alpha_steps,
                alpha_refine=alpha_refine)
            group_infos.append(ginfo)
            if cand is not None:
                work = cand
                any_accepted = True
        info["groups"] = group_infos
        info["rotations_deg"] = [g.get("rotation_deg") for g in group_infos
                                 if g.get("rotation_deg") is not None]
        accepted = [g.get("accepted_alpha", 0.0) for g in group_infos
                    if g.get("accepted_alpha", 0.0) > 0.0]
        info["accepted_alpha"] = max(accepted) if any_accepted and accepted else (1.0 if any_accepted else 0.0)
        if any_accepted:
            info["audit"] = next((g.get("audit") for g in reversed(group_infos)
                                  if g.get("accepted_alpha", 0.0) > 0.0), None)
            info["gap_after"] = round(seam_uv_gap(work, pairs2), 8)
            return work, info
        info["gap_after"] = info["gap_before"]
        info["audit"] = {"rejected": True}
        return uv.copy(), info
    k = len(involved)
    # 常见情形：一条切口连接两个 UV 岛。布局重排可能不仅平移，还会旋转岛；
    # 用 2D Procrustes（只允许 det=+1 的旋转+平移，不缩放）先刚体对齐，仍走合法/重叠检查。
    if k == 2:
        best, ginfo = _align_component_group(
            V, uv, F, FT, comp, groups, pairs2, involved, all_faces, max_alpha_steps,
            alpha_refine=alpha_refine)
        for key in ("rotation_deg", "accepted_alpha", "audit", "gap_after", "placement_split"):
            if key in ginfo:
                info[key] = ginfo[key]
        if best is None:
            info.setdefault("gap_after", info["gap_before"])
            info.setdefault("audit", {"rejected": True})
            return uv.copy(), info
        return best, info
    idx = {c: i for i, c in enumerate(involved)}
    A = np.zeros((k, k), float)
    rhs = np.zeros((k, 2), float)
    lam = 1e-6
    for a, b in pairs2:
        ca, cb = comp[a], comp[b]
        if ca == cb:
            continue
        ia, ib = idx[ca], idx[cb]
        A[ia, ia] += 1.0
        A[ib, ib] += 1.0
        A[ia, ib] -= 1.0
        A[ib, ia] -= 1.0
        d = uv[a] - uv[b]
        rhs[ia] -= d
        rhs[ib] += d
    A += np.eye(k) * lam
    try:
        t = np.linalg.solve(A, rhs)
    except Exception:
        t = np.linalg.lstsq(A, rhs, rcond=None)[0]
    info["translation_max"] = float(np.max(np.abs(t))) if k else 0.0
    comp_vts = [groups[c] for c in involved]

    def _apply_translation(alpha):
        cand = uv.copy()
        for ci, vts in enumerate(comp_vts):
            cand[vts] += alpha * t[ci]
        return cand

    a, cand, finfo = _search_legal_alpha(
        V, uv, F, FT, all_faces, _apply_translation, max_alpha_steps,
        refine=alpha_refine)
    if a > 0.0:
        info["accepted_alpha"] = float(a)
        info["audit"] = finfo
        info["gap_after"] = round(seam_uv_gap(cand, pairs2), 8)
        return cand, info
    info["gap_after"] = info["gap_before"]
    info["audit"] = {"rejected": True}
    return uv.copy(), info


def _triangles(F, FT):
    """把面扇区三角化成 (vt_a, vt_b, vt_c)，与 uv_injectivity 同口径。"""
    tris = []
    for fi in range(len(F)):
        ft = [int(x) for x in FT[fi]]
        for k in range(1, len(ft) - 1):
            tris.append((ft[0], ft[k], ft[k + 1]))
    return tris


def _tri_signed_area2(uv, tri):
    a, b, c = tri
    p0, p1, p2 = uv[a], uv[b], uv[c]
    return float((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0]))


def _distortion(uv, rest_uv, tris):
    """受影响三角形边长拉伸/压缩与面积变形综合分位（只统计非退化 rest）。"""
    vals = []
    area_rat = []
    for tri in tris:
        a, b, c = tri
        for i, j in ((a, b), (b, c), (c, a)):
            l0 = float(np.linalg.norm(rest_uv[i] - rest_uv[j]))
            if l0 < 1e-12:
                continue
            l1 = float(np.linalg.norm(uv[i] - uv[j]))
            vals.append(l1 / l0)
        ar0 = abs(_tri_signed_area2(rest_uv, tri))
        ar1 = abs(_tri_signed_area2(uv, tri))
        if ar0 > 1e-16:
            area_rat.append(ar1 / ar0)
    if not vals:
        return {"p50": 1.0, "p95": 1.0, "p99": 1.0, "max": 1.0, "area_p99": 1.0, "score": 0.0}
    v = np.asarray(vals, float)
    # 偏离 1 的幅度比；压缩与拉伸同罚
    dev = np.abs(v - 1.0)
    score = float(np.mean(dev * dev))
    return {"p50": float(np.quantile(v, 0.5)), "p95": float(np.quantile(v, 0.95)),
            "p99": float(np.quantile(v, 0.99)), "max": float(v.max()),
            "area_p99": float(np.quantile(area_rat, 0.99)) if area_rat else 1.0,
            "score": score}


def _legal_on_faces(V, uv, F, FT, faces):
    """用 uv_injectivity.audit_faces 精确检查面集；返回 (ok, info)。"""
    if not faces:
        return True, {"flipped": 0, "degenerate": 0, "overlaps": 0}
    audit = _inj.audit_faces(V, uv, F, FT, faces=sorted(set(int(x) for x in faces)),
                             include_pairs=False, compute_overlaps=True)
    # 整岛镜像不算翻转（与已有 canonical 口径一致）；但逐面 canonical 翻面必须为 0。
    ok = (audit.get("canonical_flipped_faces", 0) == 0
          and audit.get("degenerate_triangles", 0) == 0
          and audit.get("canonical_mixed_sign_faces", 0) == 0
          and audit.get("overlap_pairs", 0) == 0)
    return bool(ok), {
        "flipped": int(audit.get("canonical_flipped_faces", 0)),
        "degenerate": int(audit.get("degenerate_triangles", 0)),
        "overlaps": int(audit.get("overlap_pairs", 0)),
        "mixed": int(audit.get("canonical_mixed_sign_faces", 0)),
        "whole_island_mirrored": bool(audit.get("canonical_whole_island_mirrored", False)),
    }


def _faces_for_vts(F, FT, vts):
    vts = set(int(x) for x in vts)
    return [fi for fi, ft in enumerate(FT) if any(int(t) in vts for t in ft)]


def _distortion_within_limit(dist, ref_dist, distortion_tol):
    """精确闭合候选的畸变预算：相对上一合法状态允许微小退化，但保留绝对上限。"""
    return bool(
        dist["p99"] <= max(ref_dist["p99"] * (1.0 + distortion_tol), 1.15)
        and dist["max"] <= max(ref_dist["max"] * (1.0 + 2.0 * distortion_tol), 1.8)
        and dist["area_p99"] <= max(ref_dist["area_p99"] * (1.0 + 2.0 * distortion_tol), 2.0)
    )


def _try_repair_exact_merge(V, base_uv, rest_uv, orig, F, FT, pairs, tris,
                            all_faces, ref_dist, distortion_tol):
    """对已通过合法性审计的 base_uv 尝试逐接缝组目标修复并精确合并。

    与主流程解耦：只要存在合法的 base_uv（刚体预对齐结果或局部 ARAP 的当前最好解），
    就可以独立尝试精确闭合；成功与否只由完整合法性、重叠和畸变预算决定。
    返回 (result_or_None, options)。result 含 mode/uv/ft/info/dist。
    """
    _, repaired_FT = _snap_merge_seam_mode(base_uv, FT, pairs, "mean")
    seam_vts = sorted({int(t) for pr in pairs for t in pr})
    near_vts = set(seam_vts)
    for fi in _faces_for_vts(F, FT, seam_vts):
        near_vts.update(int(t) for t in FT[fi])
    local_faces = _faces_for_vts(F, FT, near_vts)

    def _overlap_count(uv_try):
        audit = _inj.audit_faces(
            V, uv_try, F, repaired_FT, faces=local_faces,
            include_pairs=False, compute_overlaps=True)
        return int(audit.get("overlap_pairs", 0))

    options = []
    trials = [("per_group_repair", None),
              ("per_group_repair_overlap", _overlap_count)]
    p99_lim = max(ref_dist["p99"] * (1.0 + distortion_tol), 1.15)
    max_lim = max(ref_dist["max"] * (1.0 + 2.0 * distortion_tol), 1.8)
    area_lim = max(ref_dist["area_p99"] * (1.0 + 2.0 * distortion_tol), 2.0)

    # 与 _distortion 同口径的向量化预算比，供候选坐标下降排序使用；
    # 最终是否通过仍只由完整 _distortion + 严格预算判定，不能用近似分替代审计。
    tri_arr = np.asarray(tris, int)
    if tri_arr.size:
        r0 = rest_uv[tri_arr[:, 0]]
        r1 = rest_uv[tri_arr[:, 1]]
        r2 = rest_uv[tri_arr[:, 2]]
        rest_area = np.abs((r1[:, 0] - r0[:, 0]) * (r2[:, 1] - r0[:, 1])
                           - (r1[:, 1] - r0[:, 1]) * (r2[:, 0] - r0[:, 0]))
        edge_a = np.concatenate([tri_arr[:, 0], tri_arr[:, 1], tri_arr[:, 2]])
        edge_b = np.concatenate([tri_arr[:, 1], tri_arr[:, 2], tri_arr[:, 0]])
        rest_len = np.linalg.norm(rest_uv[edge_a] - rest_uv[edge_b], axis=1)
        valid_edge = rest_len >= 1e-12
        edge_a = edge_a[valid_edge]
        edge_b = edge_b[valid_edge]
        rest_len = rest_len[valid_edge]
        valid_area = rest_area > 1e-16
    else:
        rest_area = np.zeros((0,), float)
        edge_a = edge_b = np.zeros((0,), int)
        rest_len = np.zeros((0,), float)
        valid_area = np.zeros((0,), bool)

    def _quality(uv_try):
        if len(rest_len) == 0 and not valid_area.any():
            return 0.0
        q = 0.0
        if len(rest_len):
            v = np.linalg.norm(uv_try[edge_a] - uv_try[edge_b], axis=1) / rest_len
            q = max(q, float(np.quantile(v, 0.99)) / p99_lim, float(v.max()) / max_lim)
        if valid_area.any():
            p0 = uv_try[tri_arr[:, 0]]
            p1 = uv_try[tri_arr[:, 1]]
            p2 = uv_try[tri_arr[:, 2]]
            ar = np.abs((p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1])
                        - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0]))
            ar = ar[valid_area] / rest_area[valid_area]
            q = max(q, float(np.quantile(ar, 0.99)) / area_lim)
        return max(q, 0.0)

    for repair_mode, overlap_cb in trials:
        cand_uv, repair_info = _repair_merged_seam_targets(
            base_uv, rest_uv, pairs, tris, overlap_fn=overlap_cb,
            quality_fn=_quality)
        ok_cand, info_cand = _legal_on_faces(
            V, cand_uv, F, repaired_FT, all_faces)
        dist_cand = _distortion(cand_uv, orig, tris)
        dist_ok_cand = _distortion_within_limit(dist_cand, ref_dist, distortion_tol)
        options.append({"mode": repair_mode, "legal": bool(ok_cand),
                        "distortion_ok": bool(dist_ok_cand),
                        "bad_triangles": repair_info.get("bad_triangles"),
                        "overlap_pairs": repair_info.get("overlap_pairs")})
        if ok_cand and dist_ok_cand:
            return {
                "mode": repair_mode, "uv": cand_uv, "ft": repaired_FT,
                "info": info_cand, "dist": dist_cand,
            }, options
        if ok_cand:
            relax = _try_relax_closed_candidate(
                V, cand_uv, F, FT, pairs, orig, tris, all_faces,
                ref_dist, distortion_tol)
            if relax is not None:
                options[-1]["relaxed"] = True
                options[-1]["relax_alpha"] = relax["relax_alpha"]
                return {
                    "mode": repair_mode, "uv": relax["uv"], "ft": relax["ft"],
                    "info": relax["info"], "dist": relax["dist"],
                    "relaxed": True, "relax_alpha": relax["relax_alpha"],
                }, options
    return None, options


# ---------------------------------------------------------------------------
# 局部 ARAP / preserve / seam 求解
# ---------------------------------------------------------------------------

def solve_local_uv(initial, rest_uv, F, FT, movable, seam_pairs, seam_strength,
                   preserve=1.0, arap_weight=1.0, iterations=8, seam_target=None):
    """在 movable 节点上求解 ARAP + seam 弹簧 + preserve（frozen 节点保持 initial）。

    seam_pairs: [(vt_a, vt_b), ...]；接缝目标为两侧相等（seam_target=None），或给定
    {pair_index: (xa, xb)} 目标位置（用于保持/进一步拉近）。
    返回新的 VT 副本。
    """
    uv = np.asarray(initial, float).copy()
    fixed_uv = uv.copy()  # frozen 节点坐标常量（用于消元进 RHS）
    rest_uv = np.asarray(rest_uv, float)
    n_vt = len(uv)
    movable = sorted(set(int(v) for v in movable if 0 <= int(v) < n_vt))
    mov_pos = {v: i for i, v in enumerate(movable)}
    m = len(movable)
    if m == 0:
        return uv
    tris = _triangles(F, FT)
    pairs = _pairs_vt(seam_pairs)
    try:
        from scipy import sparse
        from scipy.sparse.linalg import spsolve
    except Exception:  # pragma: no cover - scipy 是本仓库既有依赖
        raise
    # 邻接矩阵权重累计（每条无向边在面边中可能出现一次；不相邻面边共享只按边出现次数）
    edge_terms = []
    if arap_weight > 0.0:
        for tri in tris:
            a, b, c = tri
            for i, j in ((a, b), (b, c), (c, a)):
                if i == j:
                    continue
                edge_terms.append((i, j, tri))
    for it in range(max(1, int(iterations))):
        # 1) local step：每三角形最优 2D 旋转 R_t 拟合 rest edge -> current edge
        rot = {}
        for tri in tris:
            a, b, c = tri
            # 三边中点中心化更稳健；2D 旋转角度 atan2(Σ cross, Σ dot)
            cross = dot = 0.0
            for i, j in ((a, b), (b, c), (c, a)):
                x = rest_uv[j] - rest_uv[i]
                y = uv[j] - uv[i]
                cross += x[0] * y[1] - x[1] * y[0]
                dot += x[0] * y[0] + x[1] * y[1]
            ang = math.atan2(cross, dot)
            cs, sn = math.cos(ang), math.sin(ang)
            rot[tri] = np.array([[cs, -sn], [sn, cs]], float)
        rows, cols, data = [], [], []
        rhs = np.zeros((m, 2), float)

        def add_quad(i, j, w):
            """给能量 w*||u_i - u_j||^2 加刚度（只对自由度变量）。"""
            ii, jj = mov_pos.get(i), mov_pos.get(j)
            if ii is not None:
                rows.append(ii); cols.append(ii); data.append(data_w[0])
            if jj is not None:
                rows.append(jj); cols.append(jj); data.append(data_w[0])
            if ii is not None and jj is not None:
                rows.append(ii); cols.append(jj); data.append(-data_w[0])
                rows.append(jj); cols.append(ii); data.append(-data_w[0])

        data_w = [0.0]
        if arap_weight > 0.0:
            # ARAP 边项：|| (u_i - u_j) - R_t (x_i - x_j) ||^2，i<j 只加一次
            seen_edge = set()
            for i, j, tri in edge_terms:
                key = (i, j) if i < j else (j, i)
                if key in seen_edge:
                    continue
                seen_edge.add(key)
                data_w[0] = float(arap_weight)
                add_quad(i, j, arap_weight)
                r = rot[tri] @ (rest_uv[j] - rest_uv[i])
                # 线性项：-2 r·(u_i-u_j) → 方程中 +(-r) 到 rhs_i，+r 到 rhs_j
                ii, jj = mov_pos.get(i), mov_pos.get(j)
                if ii is not None:
                    rhs[ii] -= r
                    if jj is None:
                        rhs[ii] += fixed_uv[j]  # 冻结邻点消元：+u_j
                if jj is not None:
                    rhs[jj] += r
                    if ii is None:
                        rhs[jj] += fixed_uv[i]  # 冻结邻点消元：+u_i
        # preserve 项
        if preserve > 0.0:
            for v in movable:
                i = mov_pos[v]
                rows.append(i); cols.append(i); data.append(float(preserve))
                rhs[i] += float(preserve) * rest_uv[v]
        # seam 弹簧项；strength 为当前 continuation 强度
        for pi, (a, b) in enumerate(pairs):
            w = float(seam_strength)
            if w <= 0.0:
                continue
            if seam_target is not None:
                tgt = np.asarray(seam_target[pi], float)  # (x_a, x_b)
                # 能量 w * ( (u_a - u_b) - (tgt_a - tgt_b) )²
                # 简化：以目标差 d = tgt_a - tgt_b 作为期望 u_a-u_b
                d = tgt[0] - tgt[1]
            else:
                d = np.zeros(2)
            # 用弹簧力 w*(u_a - u_b - d)
            data_w[0] = w
            add_quad(a, b, w)
            ia, ib = mov_pos.get(a), mov_pos.get(b)
            # 期望 u_a-u_b=d => 方程中 a 行 -w*d, b 行 +w*d
            if ia is not None:
                rhs[ia] += w * d
                if ib is None:
                    rhs[ia] += w * fixed_uv[b]  # u_a = u_b_frozen + d
            if ib is not None:
                rhs[ib] -= w * d
                if ia is None:
                    rhs[ib] += w * fixed_uv[a]  # u_b = u_a_frozen - d
        A = sparse.coo_matrix((data, (rows, cols)), shape=(m, m)).tocsr()
        # 极小对角正则，避免无锚点平移零空间奇异
        A = A + sparse.eye(m, format="csr") * 1e-10
        X = spsolve(A, rhs)
        if X.ndim == 1:
            X = X.reshape(m, 2)
        uv_new = uv.copy()
        uv_new[movable] = X
        delta = float(np.max(np.abs(uv_new - uv)))
        uv = uv_new
        if delta < 1e-10:
            break
    return uv


def _rigid_align_uv_to_reference(uv, ref):
    """用不缩放刚体变换把闭缝松弛结果对齐回初始落位（仅消除平移/旋转规范自由度）。"""
    uv = np.asarray(uv, float)
    ref = np.asarray(ref, float)
    if len(uv) == 0:
        return uv.copy()
    cu, cr = uv.mean(axis=0), ref.mean(axis=0)
    P, Q = uv - cu, ref - cr
    cross = float(np.sum(P[:, 0] * Q[:, 1] - P[:, 1] * Q[:, 0]))
    dot = float(np.sum(P[:, 0] * Q[:, 0] + P[:, 1] * Q[:, 1]))
    if abs(cross) + abs(dot) <= 1e-15:
        return uv - cu + cr
    ang = math.atan2(cross, dot)
    c, s = math.cos(ang), math.sin(ang)
    R = np.array([[c, -s], [s, c]], float)
    return P @ R.T + cr


@dataclass(frozen=True)
class _ClosedSeamTopology:
    root_of: tuple[int, ...]
    merged_ft: list[list[int]]
    rest_triangles: tuple[tuple[int, int, int], ...]


def _closed_seam_topology(n, FT, pairs, rest_triangles):
    """Preserve ordered seam representatives and the unmerged rest mesh."""
    find, union = _union_find(n)
    for a, b in _pairs_vt(pairs):
        union(a, b)
    root_of = tuple(find(i) for i in range(n))
    merged_ft = [[root_of[int(t)] for t in face] for face in FT]
    return _ClosedSeamTopology(root_of, merged_ft, tuple(rest_triangles))


def _solve_closed_uv(initial, rest_uv, topology, iterations=20, arap_weight=1.0):
    """在“接缝已合并”的拓扑上做 2D ARAP，保持精确闭缝并降低局部畸变。

    变量是 union-find 后的共享接缝组；三角形 rest 边仍取原始未合并的 rest_uv，
    所以合并后两侧被压坏的局部形状可以重新分配回各自岛内顶点。积分器沿用标准
    ARAP 边项（每个三角形每条边计一次），不加 preserve 锚点，最后用刚体对齐消掉
    全局平移/旋转规范自由度。返回展开回原 vt 长度的 UV。
    """
    initial = np.asarray(initial, float)
    rest_uv = np.asarray(rest_uv, float)
    roots = sorted(set(topology.root_of))
    rid = {r: i for i, r in enumerate(roots)}
    group_of = np.array([rid[root] for root in topology.root_of], int)
    n_groups = len(roots)
    groups = collections.defaultdict(list)
    for i, g in enumerate(group_of):
        groups[int(g)].append(i)
    init = np.zeros((n_groups, 2), float)
    for g, vs in groups.items():
        init[g] = initial[vs].mean(axis=0)

    mtris = [(int(group_of[a]), int(group_of[b]), int(group_of[c]), (a, b, c))
             for a, b, c in topology.rest_triangles]
    has_edges = any(not (mi == mj == mk) for mi, mj, mk, _old in mtris)
    if not has_edges:
        return initial.copy()

    try:
        from scipy import sparse
        from scipy.sparse.linalg import spsolve
    except Exception:  # pragma: no cover - scipy 是本仓库既有依赖
        raise

    uv = init.copy()
    for _it in range(max(1, int(iterations))):
        rot = {}
        for mi, mj, mk, old in mtris:
            a, b, c = old
            cross = dot = 0.0
            for i, j in ((a, b), (b, c), (c, a)):
                gi, gj = int(group_of[i]), int(group_of[j])
                if gi == gj:
                    continue
                x = rest_uv[j] - rest_uv[i]
                y = uv[gj] - uv[gi]
                cross += x[0] * y[1] - x[1] * y[0]
                dot += x[0] * y[0] + x[1] * y[1]
            ang = math.atan2(cross, dot)
            c, s = math.cos(ang), math.sin(ang)
            rot[old] = np.array([[c, -s], [s, c]], float)

        rows, cols, data = [], [], []
        rhs = np.zeros((n_groups, 2), float)
        for mi, mj, mk, old in mtris:
            a, b, c = old
            R = rot[old]
            for i, j in ((a, b), (b, c), (c, a)):
                gi, gj = int(group_of[i]), int(group_of[j])
                if gi == gj:
                    continue
                w = float(arap_weight)
                rows.extend((gi, gj, gi, gj))
                cols.extend((gi, gj, gj, gi))
                data.extend((w, w, -w, -w))
                r = R @ (rest_uv[j] - rest_uv[i])
                rhs[gi] -= r
                rhs[gj] += r
        A = sparse.coo_matrix((data, (rows, cols)), shape=(n_groups, n_groups)).tocsr()
        A = A + sparse.eye(n_groups, format="csr") * 1e-10
        X = spsolve(A, rhs)
        if X.ndim == 1:
            X = X.reshape(n_groups, 2)
        new = X
        if float(np.max(np.abs(new - uv))) < 1e-10:
            uv = new
            break
        uv = new

    expanded = uv[group_of]
    return _rigid_align_uv_to_reference(expanded, initial)


def _try_relax_closed_candidate(V, base_uv, F, FT, pairs, orig, tris, all_faces,
                                ref_dist, distortion_tol, iterations=20):
    """对“合法但畸变超预算”的精确合并候选做闭缝 ARAP 松弛。

    仅接受仍满足同一合法性审计和同一畸变预算的候选；若满松弛步越界，则在
    从合法基态到满松弛解线段上尝试递减步长。返回含 compact 结果/诊断的 dict 或 None。
    """
    base_uv = np.asarray(base_uv, float)
    topology = _closed_seam_topology(len(base_uv), FT, pairs, tris)
    rel_FT = topology.merged_ft
    ok0, _info0 = _legal_on_faces(V, base_uv, F, rel_FT, all_faces)
    if not ok0:
        return None
    relaxed_uv = _solve_closed_uv(base_uv, orig, topology, iterations=iterations)
    for alpha in (1.0, 0.75, 0.5, 0.25):
        cand_uv = relaxed_uv if alpha == 1.0 else base_uv + alpha * (relaxed_uv - base_uv)
        ok, info = _legal_on_faces(V, cand_uv, F, rel_FT, all_faces)
        dist = _distortion(cand_uv, orig, tris)
        dist_ok = _distortion_within_limit(dist, ref_dist, distortion_tol)
        if ok and dist_ok:
            return {"uv": cand_uv, "ft": rel_FT, "info": info, "dist": dist,
                    "relaxed": True, "relax_alpha": float(alpha)}
    return None


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def _incremental_seam_weld_impl(V, VT, F, FT, seam_pairs, rings=4, max_rings=None,
                                increments=(0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 12.8, 25.6),
                                preserve=0.15, arap_weight=1.0, iterations=6,
                                overlap_area_tol=1e-12, distortion_tol=0.02,
                                max_alpha_steps=8, _prealign_refine=True):
    V = np.asarray(V, float) if V is not None else None
    orig = np.asarray(VT, float).copy()
    F = [[int(x) for x in f] for f in F]
    FT = [[int(x) for x in f] for f in FT]
    pairs = _pairs_vt(seam_pairs)
    report = {
        "rings_initial": (None if rings is None else int(rings)),
        "rings_used": None, "expanded": 0,
        "pairs": len(pairs), "accepted_steps": 0, "rejected": [],
        "status": "UNCHANGED", "reason": "",
        "restoration": None,
    }

    # 原始合法性基线
    all_faces = list(range(len(F)))
    orig_ok, orig_info = _legal_on_faces(V, orig, F, FT, all_faces)
    report["original_legal"] = bool(orig_ok)
    report["original_audit"] = orig_info
    if not orig_ok:
        # 原始非法则不做任何“修复式”冒险；由调用方对 A0/A1/A2 暴露
        report["status"] = "REJECT_ORIGINAL_INVALID"
        report["reason"] = "original_uv_not_legal"
        return {"status": report["status"], "VT": orig.copy(), "FT": [list(x) for x in FT],
                "report": report}

    if pairs:
        topo = simulate_weld_topology(F, FT, pairs)
        report["topology"] = topo
        if not topo["ok"]:
            report["status"] = "REJECT_TOPOLOGY"
            report["reason"] = topo["reason"]
            return {"status": report["status"], "VT": orig.copy(), "FT": [list(x) for x in FT],
                    "report": report}
    else:
        report["topology"] = {"ok": True, "reason": "no_seam_pairs"}
    if not pairs:
        # 零切缝修改对照（A1/A2）：不闭合任何切口，但仍真实跑一次求解器，
        # 验证合法初值在 ARAP+preserve 下不被带坏（原合法布局应是不动点）。
        n_vt = len(orig)
        cand = solve_local_uv(orig, orig, F, FT, list(range(n_vt)), [], seam_strength=0.0,
                              preserve=preserve, arap_weight=arap_weight, iterations=iterations)
        ok, info = _legal_on_faces(V, cand, F, FT, all_faces)
        delta = float(np.max(np.abs(cand - orig))) if n_vt else 0.0
        report["control_audit"] = info
        report["control_delta_max"] = delta
        if not ok:
            report["status"] = "REJECT_FLIP" if info.get("flipped") or info.get("degenerate") else "REJECT_OVERLAP"
            report["reason"] = "zero_cut_control_destroyed_original_uv"
            return {"status": report["status"], "VT": orig.copy(),
                    "FT": [list(x) for x in FT], "report": report}
        report["status"] = "LEGAL_UNCHANGED" if delta < 1e-8 else "LEGAL_OPTIMIZED"
        report["reason"] = "no_seam_pairs_solver_control"
        # 不动点数值噪声归零：对照必须逐值保持原合法初值
        return {"status": report["status"], "VT": (orig.copy() if delta < 1e-8 else cand),
                "FT": [list(x) for x in FT], "report": report}

    # 相关面：先限制在 seam 两端所在 vt 的连通片（全体面也可以，但真实资产多岛时更快）
    seeds = sorted({t for p in pairs for t in p})
    adj = _vt_adjacency(F, FT)
    comp = set(seeds)
    stack = list(seeds)
    while stack:
        x = stack.pop()
        for y in adj.get(x, ()):
            if y not in comp:
                comp.add(y)
                stack.append(y)
    comp_faces = _faces_for_vts(F, FT, comp)
    tris = _triangles(F, FT)
    rest_dist = _distortion(orig, orig, tris)
    # 若切口两侧是被布局拉开的不同 UV 岛，先做刚体平移预对齐（不改局部形状、仍走合法性检查）
    work_uv, pre_info = rigid_prealign_uv(
        V, orig, F, FT, pairs, all_faces, alpha_refine=_prealign_refine)
    if pre_info.get("accepted_alpha", 0.0) > 0.0:
        work_uv = work_uv
    else:
        work_uv = orig.copy()
    pre_gap_max = max(float(np.linalg.norm(work_uv[a] - work_uv[b])) for a, b in pairs)
    pre_gap0_max = max(float(np.linalg.norm(orig[a] - orig[b])) for a, b in pairs)
    # 刚体预对齐已把切缝压到数值零：直接进入精确合并复核，避免零间隙附近的数值抖动误判重叠
    pre_closed = bool(pre_info.get("accepted_alpha", 0.0) > 0.0
                      and pre_gap_max <= max(1e-9, 1e-5 * pre_gap0_max))
    pre_info["preclosed"] = pre_closed
    report["rigid_prealign"] = pre_info

    # 刚体预对齐候选本身已通过全局合法性审计：先直接尝试精确合并（两侧取平均并合并 VT）。
    # 许多真实岛对只差很小的边界离散误差，局部 ARAP 的 preserve 项反而会把边界拉回旧位置；
    # 直接 snap 若仍合法且畸变在预算内，就是零额外变形的严格闭合解。
    if pre_info.get("accepted_alpha", 0.0) > 0.0:
        snap_tried = []
        legal_snaps = []
        snap_choice = None
        snap_relaxed = False
        snap_relax_alpha = None
        for mode in ("mean", "median", "first", "last"):
            u_mode, ft_mode = _snap_merge_seam_mode(work_uv, FT, pairs, mode)
            ok_mode, info_mode = _legal_on_faces(V, u_mode, F, ft_mode, all_faces)
            dist_mode = _distortion(u_mode, orig, tris)
            dist_ok_mode = _distortion_within_limit(dist_mode, rest_dist, distortion_tol)
            snap_tried.append({"mode": mode, "legal": bool(ok_mode),
                               "distortion_ok": bool(dist_ok_mode),
                               "distortion": {k: round(v, 8) if isinstance(v, float) else v
                                              for k, v in dist_mode.items()}})
            if ok_mode:
                legal_snaps.append((mode, u_mode, ft_mode, info_mode, dist_mode))
            if ok_mode and dist_ok_mode:
                snap_choice = (mode, u_mode, ft_mode, info_mode, dist_mode)
                break
        if snap_choice is None:
            # 合法但畸变超预算：在同一预算和完整审计下做闭缝拓扑松弛。
            for mode, u_mode, ft_mode, info_mode, dist_mode in legal_snaps:
                relax = _try_relax_closed_candidate(
                    V, u_mode, F, FT, pairs, orig, tris, all_faces,
                    rest_dist, distortion_tol)
                if relax is not None:
                    snap_choice = (mode, relax["uv"], relax["ft"],
                                   relax["info"], relax["dist"])
                    snap_relaxed = True
                    snap_relax_alpha = relax["relax_alpha"]
                    break
        if snap_choice is None:
            # 记录 mean 口径供已有报告/测试读取
            first = snap_tried[0]
            report["prealign_snap"] = {
                "legal": bool(first["legal"]), "distortion_ok": bool(first["distortion_ok"]),
                "gap_before_merge": round(pre_gap_max, 8),
                "distortion": dict(first["distortion"]),
                "closed_modes_tried": [t["mode"] for t in snap_tried],
            }
        else:
            mode, snap_uv, snap_FT, snap_info, snap_dist = snap_choice
            report["prealign_snap"] = {
                "legal": True, "distortion_ok": True,
                "gap_before_merge": round(pre_gap_max, 8),
                "closure_mode": mode,
                "closed_modes_tried": [t["mode"] for t in snap_tried],
                "distortion": {k: round(v, 8) if isinstance(v, float) else v
                               for k, v in snap_dist.items()},
            }
            if snap_relaxed:
                report["prealign_snap"]["relaxed"] = True
                report["prealign_snap"]["relax_alpha"] = snap_relax_alpha
                report["final_closure_relaxed"] = True
                report["final_closure_relax_alpha"] = snap_relax_alpha
            report["status"] = "WELDED"
            report["reason"] = ("rigid_prealign_closed_relaxed_and_legal"
                                if snap_relaxed else "rigid_prealign_snap_closed_and_legal")
            report["final_closure_mode"] = mode
            report["rings_used"] = (None if rings is None else max(1, int(rings)))
            report["seam_uv_gap_initial"] = round(pre_gap0_max, 8)
            report["seam_uv_gap_before_merge"] = round(pre_gap_max, 8)
            report["accepted_steps"] = 0
            report["accepted_increments"] = []
            report["rejected"] = []
            report["distortion_before"] = {k: round(v, 8) if isinstance(v, float) else v
                                           for k, v in rest_dist.items()}
            report["distortion_after"] = dict(report["prealign_snap"]["distortion"])
            report["final_audit"] = snap_info
            report["final_distortion"] = dict(report["prealign_snap"]["distortion"])
            report["final_legal"] = True
            return {"status": "WELDED", "VT": snap_uv, "FT": snap_FT, "report": report}

    cur_rings = None if rings is None else max(1, int(rings))
    if max_rings is None:
        max_rings = 8 if cur_rings is not None else None
    best = orig.copy()
    best_dist = rest_dist

    def region_for(r):
        return region_geodesic_rings(F, FT, seeds, r)

    def check_candidate(cand_uv, prev_uv, prev_dist, faces):
        ok, info = _legal_on_faces(V, cand_uv, F, FT, faces)
        if not ok:
            if info.get("overlaps", 0):
                return False, "REJECT_OVERLAP", info
            if info.get("flipped", 0) or info.get("degenerate", 0) or info.get("mixed", 0):
                return False, "REJECT_FLIP", info
            return False, "REJECT_LEGAL", info
        d = _distortion(cand_uv, orig, tris)
        # 畸变不退化：允许切口闭合带来有限的局部畸变，但 p99/最大边拉伸不得超出
        # 「上一合法状态 + 容差」且带有绝对上限；超过则拒绝这一步。
        if (d["p99"] > max(prev_dist["p99"] * (1.0 + distortion_tol), 1.15)
                or d["max"] > max(prev_dist["max"] * (1.0 + 2.0 * distortion_tol), 1.8)
                or d["area_p99"] > max(prev_dist["area_p99"] * (1.0 + 2.0 * distortion_tol), 2.0)):
            return False, "REJECT_DISTORTION", {"distortion": d, "prev": prev_dist}
        return True, "OK", {"distortion": d}

    attempts = 0
    while True:
        attempts += 1
        rm = region_for(cur_rings)
        movable = [v for v in rm]
        report["rings_used"] = cur_rings
        # 若区域包含连通片全部节点，frozen 为空：preserve 项充当平移锚
        cur_best = work_uv.copy()
        cur_dist = rest_dist
        accepted = []
        rejected = []
        expanded_needed = False
        for strength in (() if pre_closed else increments):
            cand = solve_local_uv(cur_best, work_uv, F, FT, movable, pairs,
                                  seam_strength=float(strength),
                                  preserve=preserve, arap_weight=arap_weight,
                                  iterations=iterations)
            # 可行线搜索：只接受相对当前 best 合法且不退化的一步
            alpha = 1.0
            step_ok = False
            step_info = None
            step_code = None
            for _ in range(max(1, int(max_alpha_steps))):
                trial = cur_best + alpha * (cand - cur_best)
                ok, code, info = check_candidate(trial, cur_best, cur_dist, all_faces)
                if ok:
                    cur_best = trial
                    cur_dist = info["distortion"]
                    accepted.append({"strength": float(strength), "alpha": alpha})
                    step_ok = True
                    step_info = info
                    step_code = "OK"
                    break
                step_info = info
                step_code = code
                if code in ("REJECT_OVERLAP", "REJECT_FLIP"):
                    # 不把线搜索的中间失败当成最终失败；缩小步长再试
                    alpha *= 0.5
                    continue
                break
            if not step_ok:
                rejected.append({"strength": float(strength), "code": step_code, "info": step_info})
        # accepted 内是否已把 seam 距离收够；如果全程无接受：
        if not accepted and not pre_closed:
            last_code = rejected[-1].get("code") if rejected else None
            if last_code in ("REJECT_OVERLAP", "REJECT_FLIP", "REJECT_DISTORTION"):
                if cur_rings is not None and (max_rings is None or cur_rings < max_rings):
                    cur_rings = min((max_rings if max_rings is not None else cur_rings * 2),
                                    cur_rings * 2)
                    report["expanded"] += 1
                    report["expand_reason"] = last_code
                    report["rejected"] = rejected
                    continue
            # 解耦：局部 ARAP 没有任何可接受步，不代表精确闭合不可行。work_uv 仍是
            # 通过合法性审计的刚体预对齐基态；直接对基态尝试逐接缝组精确闭合，
            # 避免“ARAP 不接受步”把后续本可合法的拓扑合并一并否决。
            repair_res, repair_options = _try_repair_exact_merge(
                V, cur_best, work_uv, orig, F, FT, pairs, tris,
                all_faces, cur_dist, distortion_tol)
            if repair_res is not None:
                report["status"] = "WELDED"
                report["reason"] = "seam_closed_and_legal"
                report["rings_used"] = cur_rings
                report["accepted_steps"] = 0
                report["accepted_increments"] = []
                report["rejected"] = rejected
                report["seam_uv_gap_initial"] = round(pre_gap0_max, 8)
                report["seam_uv_gap_before_merge"] = round(pre_gap_max, 8)
                report["distortion_before"] = {k: round(v, 8) if isinstance(v, float) else v
                                               for k, v in rest_dist.items()}
                report["distortion_after"] = {k: round(v, 8) if isinstance(v, float) else v
                                              for k, v in repair_res["dist"].items()}
                report["final_closure_mode"] = repair_res["mode"]
                if repair_res.get("relaxed"):
                    report["final_closure_relaxed"] = True
                    report["final_closure_relax_alpha"] = repair_res.get("relax_alpha")
                report["final_closure_options"] = repair_options
                report["final_audit"] = repair_res["info"]
                report["final_distortion"] = {k: round(v, 8) if isinstance(v, float) else v
                                              for k, v in repair_res["dist"].items()}
                report["final_legal"] = True
                return {"status": "WELDED", "VT": repair_res["uv"],
                        "FT": repair_res["ft"], "report": report}
            report["final_closure_options"] = repair_options
            report["status"] = last_code or "REJECT_DISTORTION"
            report["reason"] = "all_increments_rejected"
            report["final_legal"] = False
            report["final_audit"] = rejected[-1].get("info") if rejected else None
            report["rejected"] = rejected
            return {"status": report["status"], "VT": orig.copy(),
                    "FT": [list(x) for x in FT], "report": report}

        # 记录本环数下的求解状态
        seam_before = max(float(np.linalg.norm(orig[a] - orig[b])) for a, b in pairs)
        seam_gap = max(float(np.linalg.norm(cur_best[a] - cur_best[b])) for a, b in pairs)
        report["seam_uv_gap_initial"] = round(seam_before, 8)
        report["seam_uv_gap_before_merge"] = round(seam_gap, 8)
        report["accepted_steps"] = len(accepted)
        report["accepted_increments"] = accepted
        report["rejected"] = rejected
        report["distortion_before"] = {k: round(v, 8) if isinstance(v, float) else v
                                       for k, v in rest_dist.items()}
        report["distortion_after"] = {k: round(v, 8) if isinstance(v, float) else v
                                      for k, v in cur_dist.items()}

        # 最终真正消除切缝：精确合并 vt ID，并令两侧 UV 完全相等。
        # 依次尝试 mean / median / first / last 代表坐标；极小三角形上 mean 可能刚好压翻，
        # 改取某一侧原角点即可合法闭合，但始终走同一严格合法性+畸变门槛。
        final_options = []
        merged_uv = None
        new_FT = None
        final_ok = False
        final_info = None
        final_dist = None
        final_dist_ok = False
        legal_final_snaps = []
        for mode in ("mean", "median", "first", "last"):
            u_mode, ft_mode = _snap_merge_seam_mode(cur_best, FT, pairs, mode)
            ok_mode, info_mode = _legal_on_faces(V, u_mode, F, ft_mode, all_faces)
            dist_mode = _distortion(u_mode, orig, tris)
            dist_ok_mode = _distortion_within_limit(dist_mode, cur_dist, distortion_tol)
            final_options.append({"mode": mode, "legal": bool(ok_mode),
                                  "distortion_ok": bool(dist_ok_mode)})
            if ok_mode:
                legal_final_snaps.append((mode, u_mode, ft_mode, info_mode, dist_mode))
            if merged_uv is None:
                merged_uv, new_FT = u_mode, ft_mode
                final_ok, final_info, final_dist, final_dist_ok = ok_mode, info_mode, dist_mode, dist_ok_mode
            if ok_mode and dist_ok_mode:
                merged_uv, new_FT = u_mode, ft_mode
                final_ok, final_info, final_dist, final_dist_ok = ok_mode, info_mode, dist_mode, dist_ok_mode
                report["final_closure_mode"] = mode
                break
        if not (final_ok and final_dist_ok):
            # 精确合并已合法、只超畸变预算时，先在闭缝拓扑上做 ARAP 松弛，
            # 仍用同一 cur_dist 预算与完整合法性审计验收。
            for mode, u_mode, ft_mode, info_mode, dist_mode in legal_final_snaps:
                relax = _try_relax_closed_candidate(
                    V, u_mode, F, FT, pairs, orig, tris, all_faces,
                    cur_dist, distortion_tol)
                if relax is not None:
                    merged_uv, new_FT = relax["uv"], relax["ft"]
                    final_ok, final_info = True, relax["info"]
                    final_dist, final_dist_ok = relax["dist"], True
                    report["final_closure_mode"] = mode
                    report["final_closure_relaxed"] = True
                    report["final_closure_relax_alpha"] = relax["relax_alpha"]
                    final_options.append({"mode": mode, "legal": True,
                                          "distortion_ok": True,
                                          "relaxed": True,
                                          "relax_alpha": relax["relax_alpha"]})
                    break
        if not (final_ok and final_dist_ok):
            # 逐接缝组独立选目标坐标：全局 first/last/mean 仍失败时，不同接缝组可能需要
            # 不同侧的代表点；修复后仍走同一完整合法性 + 畸变上限检查。
            repair_res, repair_options = _try_repair_exact_merge(
                V, cur_best, work_uv, orig, F, FT, pairs, tris,
                all_faces, cur_dist, distortion_tol)
            final_options.extend(repair_options)
            if repair_res is not None:
                merged_uv, new_FT = repair_res["uv"], repair_res["ft"]
                final_ok, final_info = True, repair_res["info"]
                final_dist, final_dist_ok = repair_res["dist"], True
                report["final_closure_mode"] = repair_res["mode"]
                if repair_res.get("relaxed"):
                    report["final_closure_relaxed"] = True
                    report["final_closure_relax_alpha"] = repair_res.get("relax_alpha")
            elif accepted:
                # 再解耦一层：局部 ARAP 可能把形状带到一个“当前最好解无法精确闭合”
                # 的状态，而刚体预对齐基态 work_uv 本身合法且可能直接精确闭合；
                # 两个基态独立评估，畸变预算分别以各自合法基态参考。
                alt_res, alt_options = _try_repair_exact_merge(
                    V, work_uv, work_uv, orig, F, FT, pairs, tris,
                    all_faces, rest_dist, distortion_tol)
                final_options.extend(alt_options)
                if alt_res is not None:
                    merged_uv, new_FT = alt_res["uv"], alt_res["ft"]
                    final_ok, final_info = True, alt_res["info"]
                    final_dist, final_dist_ok = alt_res["dist"], True
                    report["final_closure_mode"] = alt_res["mode"]
                    report["final_closure_base"] = "prealign_work_uv"
                    if alt_res.get("relaxed"):
                        report["final_closure_relaxed"] = True
                        report["final_closure_relax_alpha"] = alt_res.get("relax_alpha")
        report["final_closure_options"] = final_options
        report["final_audit"] = final_info
        report["final_distortion"] = {k: round(v, 8) if isinstance(v, float) else v
                                      for k, v in final_dist.items()}
        report["final_legal"] = bool(final_ok)
        if not final_ok or not final_dist_ok:
            # 最终合并（精确相等）才暴露重叠/翻转/畸变 → 先扩大可动区重试，而不是直接判切缝不可收
            if cur_rings is not None and (max_rings is None or cur_rings < max_rings):
                cur_rings = min((max_rings if max_rings is not None else cur_rings * 2), cur_rings * 2)
                report["expanded"] += 1
                report["expand_reason"] = ("final_overlap_or_flip" if not final_ok else "final_distortion")
                continue
            if not final_ok:
                report["status"] = ("REJECT_FLIP" if final_info.get("flipped") or final_info.get("degenerate")
                                     else "REJECT_OVERLAP")
                report["reason"] = "final_weld_not_legal"
                return {"status": report["status"], "VT": orig.copy(),
                        "FT": [list(x) for x in FT], "report": report}
            report["status"] = "REJECT_DISTORTION"
            report["reason"] = "final_weld_distortion_exceeds_limit"
            return {"status": report["status"], "VT": orig.copy(),
                    "FT": [list(x) for x in FT], "report": report}
        report["status"] = "WELDED"
        report["reason"] = "seam_closed_and_legal"
        report.setdefault("final_closure_mode", "mean")
        return {"status": "WELDED", "VT": merged_uv, "FT": new_FT, "report": report}


def incremental_seam_weld(V, VT, F, FT, seam_pairs, rings=4, max_rings=None,
                          increments=(0.05, 0.1, 0.2, 0.4, 0.8, 1.6, 3.2, 6.4, 12.8, 25.6),
                          preserve=0.15, arap_weight=1.0, iterations=6,
                          overlap_area_tol=1e-12, distortion_tol=0.02,
                          max_alpha_steps=8):
    """保留原 UV 初值的增量式切口缝合。

    rings: 初始可动区环数；None=全岛。overlap/flip 时自动扩大 rings 重试。
    先跑“最大合法预对齐步长”的二分精修；若整体失败，再独立跑一次旧的
    1/2^k 粗步长预对齐作为备选合法基态。两条路都使用同一最终合法性/畸变审计，
    谁成功就返回谁；两者都失败返回精修版结果。这样保留粗步长在密集布局中
    错峰落位的优势，而不是用精修结果单向覆盖它。
    """
    kw = dict(rings=rings, max_rings=max_rings, increments=increments,
              preserve=preserve, arap_weight=arap_weight, iterations=iterations,
              overlap_area_tol=overlap_area_tol, distortion_tol=distortion_tol,
              max_alpha_steps=max_alpha_steps)
    primary = _incremental_seam_weld_impl(
        V, VT, F, FT, seam_pairs, _prealign_refine=True, **kw)
    if (primary.get("status") == "WELDED"
            or not str(primary.get("status", "")).startswith("REJECT_")
            or primary.get("status") in ("REJECT_ORIGINAL_INVALID", "REJECT_TOPOLOGY")):
        return primary
    coarse = _incremental_seam_weld_impl(
        V, VT, F, FT, seam_pairs, _prealign_refine=False, **kw)
    if coarse.get("status") == "WELDED":
        coarse.setdefault("report", {})["prealign_fallback"] = "coarse_halving"
        return coarse
    return primary


def seam_cut_length_mm(V, cut_edges):
    """切口 3D 长度（mm）——与 uv_seam_metrics 的缝长同口径：按 3D 边长累加。
    注意这不是 UV 两侧间距；UV 间距只用于求解器内部闭合监测。"""
    V = np.asarray(V, float)
    return float(sum(float(np.linalg.norm(V[int(e[0])] - V[int(e[1])])) for e in cut_edges) * 1000.0)


def seam_uv_gap(uv, pairs):
    """待焊角点对的当前 UV 间距之和（UV 单位，仅求解器内部闭合诊断；不是 3D 缝长）。"""
    return float(sum(float(np.linalg.norm(uv[int(a)] - uv[int(b)])) for a, b in _pairs_vt(pairs)))


def _load_uv_obj(path):
    from uv import uv_semantic_core as core
    return core.load_obj(path)


def main(argv=None):
    """命令行：对单个 OBJ + 3D 切口边 JSON 跑一次增量缝合，输出候选 OBJ/JSON 报告。

    用法：
      python3 -m uv.uv_incremental_weld --obj in.obj --cut-edges cut.json \
          --rings 4 --max-rings 8 --out-obj candidate.obj --report report.json
    切口边为 0-based 3D 顶点索引列表 [[u,v], ...]（也接受 {"cut_edges": [...]}）。
    `--cut-edges` 省略时跑零切缝修改对照（不输出新 UV）。绝不覆盖输入 OBJ。
    """
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument("--obj", required=True)
    ap.add_argument("--cut-edges", default=None)
    ap.add_argument("--rings", type=int, default=4, help="0/省略语义见 --full-island")
    ap.add_argument("--full-island", action="store_true")
    ap.add_argument("--max-rings", type=int, default=8)
    ap.add_argument("--preserve", type=float, default=0.15)
    ap.add_argument("--iterations", type=int, default=6)
    ap.add_argument("--distortion-tol", type=float, default=0.02)
    ap.add_argument("--out-obj", default=None)
    ap.add_argument("--report", default=None)
    args = ap.parse_args(argv)
    V, VT, F, FT = _load_uv_obj(args.obj)
    cut = None
    if args.cut_edges:
        with open(args.cut_edges, encoding="utf-8") as fh:
            raw = json.load(fh)
        cut = raw.get("cut_edges", []) if isinstance(raw, dict) else raw
        cut = [tuple(int(x) for x in e[:2]) for e in cut]
        pairs = resolve_corner_pairs(F, FT, cut)
    else:
        pairs = []
    rings = None if args.full_island else args.rings
    res = incremental_seam_weld(V, VT, F, FT, pairs, rings=rings,
                                max_rings=(None if args.full_island else args.max_rings),
                                preserve=args.preserve, iterations=args.iterations,
                                distortion_tol=args.distortion_tol)
    report = dict(res["report"])
    report["status"] = res["status"]
    report["cut_edges"] = len(cut) if cut is not None else 0
    report["cut_length_mm"] = round(seam_cut_length_mm(V, cut), 3) if cut else 0.0
    report["input"] = os.path.abspath(args.obj)
    report["mode"] = ("zero_cut_control" if not pairs else
                      ("full_island" if args.full_island else f"local_{args.rings}_ring"))
    if res["status"] in ("WELDED", "LEGAL_OPTIMIZED") and args.out_obj:
        if os.path.abspath(args.out_obj) == os.path.abspath(args.obj):
            raise SystemExit("refusing to overwrite input OBJ")
        from uv import uv_legalize as lg
        attr_info = lg.write_uv_obj_preserving(args.obj, args.out_obj, V, res["VT"], F, res["FT"], V, F)
        report["normals_preserved"] = attr_info["normals_preserved"]
        report["metadata_preserved"] = attr_info["metadata_preserved"]
        V2, VT2, F2, FT2 = _load_uv_obj(args.out_obj)
        rok, rinfo = _legal_on_faces(V2, VT2, F2, FT2, list(range(len(F2))))
        report["output"] = os.path.abspath(args.out_obj)
        report["reload_legal"] = bool(rok)
        report["reload_audit"] = rinfo
    if args.report:
        from proc_io import write_json
        write_json(args.report, report, indent=2, allow_nan=True)
    print(json.dumps({k: report.get(k) for k in
                      ("status", "reason", "mode", "pairs", "rings_used", "expanded",
                       "original_legal", "final_legal", "reload_legal")},
                     ensure_ascii=False))
    return 0 if res["status"] in ("WELDED", "LEGAL_UNCHANGED", "LEGAL_OPTIMIZED") else 2


if __name__ == "__main__":
    raise SystemExit(main())
