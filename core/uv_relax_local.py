# -*- coding: utf-8 -*-
"""uv_relax_local.py — 受约束的局部 UV 自交松弛。

从 core/uv_minimal_repair.py 拆出：保持 `relax_self_overlaps` 及其参数归一化、
局部邻域状态构造、坐标下降 sweep 与最终回滚验证语义不变。
"""
from __future__ import annotations
import collections
import numpy as np

from core import uv_injectivity as inj  # noqa: E402
from core import uv_params as _uv_params  # noqa: E402
from core import uv_weld_view as WV  # noqa: E402


def _tri_signed2(a, b, c):
    return float((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))


def _chart_face_edges(FTo, faces):
    """chart 原始面边（非三角化内对角线），返回 (edges, boundary_nodes)。"""
    cnt = {}
    for fi in faces:
        ft = [int(t) for t in FTo[int(fi)]]
        n = len(ft)
        for k in range(n):
            a, b = ft[k], ft[(k + 1) % n]
            key = (a, b) if a < b else (b, a)
            cnt[key] = cnt.get(key, 0) + 1
    edges = list(cnt.keys())
    boundary = {u for (a, b), c in cnt.items() if c == 1 for u in (a, b)}
    return edges, boundary


_RELAX_DEFAULTS = {
    "res": 2048, "ring": 0, "max_sweeps": 8, "max_move_px": 2.0,
    "area_tol": 1e-12, "zero_tol": 1e-12, "verbose": False,
}
normalize_relax_params = _uv_params.make_param_normalizer(
    _RELAX_DEFAULTS, "relax_self_overlaps")
_RELAX_STEPS = (1.0, 0.5, 0.25, 0.125, 0.0625, 0.03125)
_RELAX_DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))


def _relax_bbox(p):
    return np.array([p[:, 0].min(), p[:, 1].min(), p[:, 0].max(), p[:, 1].max()], float)


def _relax_bbox_hits(box, boxes):
    eps = 1e-12
    return np.where((boxes[:, 2] > box[0] + eps) & (boxes[:, 0] < box[2] - eps) &
                    (boxes[:, 3] > box[1] + eps) & (boxes[:, 1] < box[3] - eps))[0]


def _build_relax_chart(ctx, ci, faces):
    """为单个 chart 装配松弛状态：tri/边邻接、重叠账本、可动节点与初始能量。"""
    VT = ctx["VT"]; VT0 = ctx["VT0"]; view = ctx["view"]; cfg = ctx["cfg"]; px = ctx["px"]
    area_tol = cfg["area_tol"]; ring = cfg["ring"]
    Fw = view["Fw"]; FTo = view["FT_orig"]
    tris = inj.triangle_faces(VT, Fw, FTo, faces)
    if len(tris) < 2:
        return None
    pairs0, area0, _byface = inj.find_overlaps(tris, area_tol=area_tol)
    if not pairs0 or area0 <= 0.0:
        return None
    T = len(tris)
    tri_uids = [tuple(int(x) for x in t["vt3"]) for t in tris]
    pts = np.array([t["pts"] for t in tris], float).copy()
    orig_a2 = np.array([_tri_signed2(p[0], p[1], p[2]) for p in pts], float)
    orig_sign = np.where(orig_a2 < 0.0, -1.0, 1.0)
    chart_nodes = sorted({u for t in tri_uids for u in t})
    node_tris = collections.defaultdict(list)
    for ti, t in enumerate(tri_uids):
        for u in t:
            node_tris[u].append(ti)
    edges, boundary = _chart_face_edges(FTo, faces)
    # 三元组内所有无向边也加入邻接（三角化内对角线用于邻域扩张）
    tri_edges = set()
    for t in tri_uids:
        for k in range(3):
            a, b = t[k], t[(k + 1) % 3]
            tri_edges.add((a, b) if a < b else (b, a))
    all_edges = sorted(set(edges) | tri_edges)
    edge_len0 = np.array([float(np.linalg.norm(np.asarray(VT0[e[0]], float) - np.asarray(VT0[e[1]], float)))
                          for e in all_edges], float)
    node_edges = collections.defaultdict(list)
    adj = collections.defaultdict(set)
    for ei, (a, b) in enumerate(all_edges):
        node_edges[a].append(ei); node_edges[b].append(ei)
        adj[a].add(b); adj[b].add(a)
    # 初始重叠账本
    ov_pairs = {}
    for j, i, ar in pairs0:
        key = (min(int(j), int(i)), max(int(j), int(i)))
        ov_pairs[key] = float(ar)
    seed_nodes = set()
    for (i, j) in ov_pairs:
        seed_nodes.update(tri_uids[i]); seed_nodes.update(tri_uids[j])
    if int(ring) <= 2:
        movable = set(seed_nodes); frontier = set(seed_nodes)
        for _ in range(int(ring)):
            nxt = set()
            for u in frontier:
                for w in adj.get(u, ()):
                    if w not in movable:
                        nxt.add(w)
            movable |= nxt; frontier = nxt
    else:
        movable = set(chart_nodes) - set(boundary)
        if not movable:
            movable = set(chart_nodes)
    movable = sorted(movable)
    if not movable:
        return None
    orig_pos = {u: np.array(VT0[u], float) for u in chart_nodes}
    pos = {u: orig_pos[u].copy() for u in chart_nodes}
    bb = _relax_bbox(np.array([orig_pos[u] for u in chart_nodes], float))
    # 初始 bboxes / 能量
    bboxes = np.array([_relax_bbox(pts[i]) for i in range(T)], float)
    edge_e = 0.0
    for ei, (a, b) in enumerate(all_edges):
        if a in movable or b in movable:
            L = float(np.linalg.norm(pos[a] - pos[b]))
            L0 = max(float(edge_len0[ei]), 1e-9)
            edge_e += ((L - L0) / L0) ** 2
    move_e = 0.0
    cur_ov = float(sum(ov_pairs.values()))
    cur_energy = cur_ov * px + 0.05 * edge_e + 0.001 * move_e
    max_move_uv = float(cfg["max_move_px"]) / float(cfg["res"])
    node_order = sorted(movable, key=lambda u: (-sum(1 for ti in node_tris[u]
                                                    if any(ti in k for k in ov_pairs)), u))
    return dict(VT=VT, ci=ci, faces=faces, area0=float(area0), tri_uids=tri_uids, pts=pts,
                orig_sign=orig_sign, node_tris=node_tris, all_edges=all_edges,
                edge_len0=edge_len0, node_edges=node_edges, movable=movable,
                orig_pos=orig_pos, pos=pos, bb=bb, bboxes=bboxes, edge_e=edge_e,
                move_e=move_e, ov_pairs=ov_pairs, cur_ov=cur_ov, cur_energy=cur_energy,
                max_move_uv=max_move_uv, node_order=node_order, sweeps_done=0,
                res=cfg["res"], area_tol=area_tol, zero_tol=cfg["zero_tol"],
                px=px)


def _best_relax_move(st, cur, u):
    """为节点 u 在当前状态中搜索最优可行位移；无改善返回 None。"""
    tri_uids = st["tri_uids"]; pts = st["pts"]; orig_sign = st["orig_sign"]
    node_tris = st["node_tris"]; all_edges = st["all_edges"]; edge_len0 = st["edge_len0"]
    node_edges = st["node_edges"]; orig_pos = st["orig_pos"]; pos = st["pos"]; bb = st["bb"]
    bboxes = st["bboxes"]; max_move_uv = st["max_move_uv"]; res = st["res"]
    area_tol = st["area_tol"]; zero_tol = st["zero_tol"]; px = st["px"]
    edge_e = cur["edge_e"]; move_e = cur["move_e"]; ov_pairs = cur["ov_pairs"]
    cur_ov = cur["cur_ov"]; cur_energy = cur["cur_energy"]
    p_old = pos[u].copy()
    best = None
    # 每步只考虑不超出 chart 原 bbox / 最大位移
    for step_px in _RELAX_STEPS:
        step = step_px / float(res)
        if step > max_move_uv * 1.2:
            continue
        for dx, dy in _RELAX_DIRS:
            p_new = p_old + np.array([dx * step, dy * step], float)
            if (p_new[0] < bb[0] - 1e-12 or p_new[0] > bb[2] + 1e-12 or
                    p_new[1] < bb[1] - 1e-12 or p_new[1] > bb[3] + 1e-12):
                continue
            if float(np.linalg.norm(p_new - orig_pos[u])) > max_move_uv + 1e-12:
                continue
            changed = node_tris.get(u, [])
            if not changed:
                continue
            changed_set = set(changed)
            cand_pts = {}
            ok = True
            for ti in changed:
                t = tri_uids[ti]
                arr = np.array([pos[x] for x in t], float)
                arr = arr.copy()
                for k, x in enumerate(t):
                    if x == u:
                        arr[k] = p_new
                a2 = _tri_signed2(arr[0], arr[1], arr[2])
                if a2 * orig_sign[ti] <= max(zero_tol, 1e-18):
                    ok = False; break
                cand_pts[ti] = arr
            if not ok:
                continue
            # 旧重叠项：涉及 changed 的所有对
            old_sum = sum(ar for (i, j), ar in ov_pairs.items()
                          if i in changed_set or j in changed_set)
            # 新重叠候选：bbox 过滤 + SAT/裁剪
            cand_boxes = bboxes.copy()
            for ti, arr in cand_pts.items():
                cand_boxes[ti] = np.array([arr[:, 0].min(), arr[:, 1].min(),
                                           arr[:, 0].max(), arr[:, 1].max()], float)
            new_pairs = {}
            seen = set()
            for ti in changed:
                arr_i = cand_pts[ti]
                box_i = cand_boxes[ti]
                hits = _relax_bbox_hits(box_i, cand_boxes)
                for tj in hits:
                    tj = int(tj)
                    if tj == ti:
                        continue
                    key = (ti, tj) if ti < tj else (tj, ti)
                    if key in seen:
                        continue
                    seen.add(key)
                    arr_j = cand_pts[tj] if tj in changed_set else pts[tj]
                    hit_ov, ar = inj.tri_positive_overlap(arr_i, arr_j, area_tol=area_tol)
                    if hit_ov:
                        new_pairs[key] = ar
            ov_new = cur_ov - old_sum + sum(new_pairs.values())
            if ov_new >= cur_ov - 1e-18:
                continue
            # 局部畸变/位移能量差（只算受影响的边与节点 u）
            new_edge_e = edge_e
            for ei in node_edges.get(u, []):
                a, b = all_edges[ei]
                pao = pos[a]; pbo = pos[b]
                pan = p_new if a == u else pos[a]
                pbn = p_new if b == u else pos[b]
                L0 = max(float(edge_len0[ei]), 1e-9)
                e_old = ((float(np.linalg.norm(pao - pbo)) - L0) / L0) ** 2
                e_new = ((float(np.linalg.norm(pan - pbn)) - L0) / L0) ** 2
                new_edge_e += e_new - e_old
            move_new = move_e
            d_old = float(np.sum((p_old - orig_pos[u]) ** 2)) * px
            d_new = float(np.sum((p_new - orig_pos[u]) ** 2)) * px
            move_new += d_new - d_old
            e_new_total = ov_new * px + 0.05 * new_edge_e + 0.001 * move_new
            gain = cur_energy - e_new_total
            if gain > 1e-12 and (best is None or gain > best[0]):
                best = (gain, p_new, ov_new, new_edge_e, move_new, new_pairs,
                        cand_pts, cand_boxes)
    return best


def _run_relax_sweeps(st, cfg):
    """对单 chart 状态执行坐标下降 sweep，原地更新 VT/pos/pts/bboxes。"""
    VT = st["VT"]; node_tris = st["node_tris"]; pts = st["pts"]; orig_pos = st["orig_pos"]
    pos = st["pos"]; bboxes = st["bboxes"]; node_order = st["node_order"]
    area_tol = st["area_tol"]; px = st["px"]
    cur = dict(edge_e=st["edge_e"], move_e=st["move_e"], ov_pairs=st["ov_pairs"],
               cur_ov=st["cur_ov"], cur_energy=st["cur_energy"])
    sweeps_done = 0
    for _sweep in range(int(cfg["max_sweeps"])):
        if cur["cur_ov"] <= area_tol:
            break
        sweeps_done += 1
        any_move = False
        for u in node_order:
            if cur["cur_ov"] <= area_tol:
                break
            best = _best_relax_move(st, cur, u)
            if best is None:
                continue
            gain, p_new, ov_new, edge_e, move_e, new_pairs, cand_pts, cand_boxes = best
            # 应用
            pos[u] = p_new
            VT[u] = p_new
            changed_set = set(node_tris[u])
            for ti, arr in cand_pts.items():
                pts[ti] = arr
                bboxes[ti] = cand_boxes[ti]
            cur["ov_pairs"] = {k: v for k, v in cur["ov_pairs"].items()
                               if not (k[0] in changed_set or k[1] in changed_set)}
            cur["ov_pairs"].update(new_pairs)
            cur["cur_ov"] = ov_new
            cur["cur_energy"] = ov_new * px + 0.05 * edge_e + 0.001 * move_e
            cur["edge_e"] = edge_e
            cur["move_e"] = move_e
            any_move = True
        if not any_move:
            break
    st["sweeps_done"] = sweeps_done
    return sweeps_done


def _finalize_relax_chart(st, ctx):
    """最终精确验证单 chart：合法且重叠严格下降才接受，否则回滚并生成日志条目。"""
    VT = ctx["VT"]; VT0 = ctx["VT0"]; view = ctx["view"]; cfg = ctx["cfg"]; px = ctx["px"]
    res = cfg["res"]; ring = cfg["ring"]; area_tol = cfg["area_tol"]; zero_tol = cfg["zero_tol"]
    Fw = view["Fw"]; FTo = view["FT_orig"]
    faces = st["faces"]; ci = st["ci"]; tri_uids = st["tri_uids"]; movable = st["movable"]
    orig_pos = st["orig_pos"]; pos = st["pos"]; area0 = st["area0"]; sweeps_done = st["sweeps_done"]
    # 最终精确验证：整 chart audit 合法 + 重叠严格下降，否则回滚
    tris_final = inj.triangle_faces(VT, Fw, FTo, faces)
    _pairs_f, area_f, _ = inj.find_overlaps(tris_final, area_tol=area_tol)
    ar = inj.audit_faces(view["Vw"], VT, Fw, FTo, faces, zero_tol=zero_tol,
                         area_tol=area_tol, include_pairs=False, compute_overlaps=False)
    # 注意：flipped_faces 是 raw 有向面积符号，3D 绕序局部反置的面本来就可能为负；
    # 这里约束的是逐三角原始符号不变 + canonical（绕序归一）无翻面/无退化。
    ok_final = (area_f < area0 - 1e-15 and
                int(ar["degenerate_triangles"]) == 0 and int(ar["canonical_flipped_faces"]) == 0)
    if ok_final:
        moved_nodes = sum(1 for u in movable if float(np.linalg.norm(pos[u] - orig_pos[u])) > 1e-15)
        max_move = max((float(np.linalg.norm(pos[u] - orig_pos[u])) * res for u in movable), default=0.0)
        entry = dict(chart=int(ci), ring=int(ring), faces=int(len(faces)),
                     movable_nodes=len(movable), moved_nodes=moved_nodes,
                     overlap_px_before=round(area0 * px, 3), overlap_px_after=round(area_f * px, 3),
                     overlap_reduction_pct=round(100.0 * (1.0 - area_f / max(area0, 1e-30)), 2),
                     max_displacement_px=round(max_move, 4), sweeps=int(sweeps_done),
                     accepted=True)
        if cfg["verbose"]:
            print("  relax chart %d faces=%d movable=%d %.2f->%.2f px sweeps=%d" % (
                ci, len(faces), len(movable), area0 * px, area_f * px, sweeps_done), flush=True)
        return entry
    VT[list({u for t in tri_uids for u in t})] = VT0[list({u for t in tri_uids for u in t})]
    return dict(chart=int(ci), ring=int(ring), faces=int(len(faces)),
                movable_nodes=len(movable), moved_nodes=0,
                overlap_px_before=round(area0 * px, 3), overlap_px_after=round(area0 * px, 3),
                overlap_reduction_pct=0.0, max_displacement_px=0.0, sweeps=int(sweeps_done),
                accepted=False,
                reject_reason=dict(area_after=round(area_f * px, 3),
                                   flips=int(ar["flipped_faces"]),
                                   degenerate=int(ar["degenerate_triangles"]),
                                   canonical_flips=int(ar["canonical_flipped_faces"])))


def relax_self_overlaps(V, VT, F, FT, params=None, **overrides):
    """受约束的局部 UV 松弛（P0 自交实验）：只移动重叠局部邻域，锁定其余 UV。

    ring:
      0 = 仅重叠三角涉及的 UV 顶点；
      1 = 一环邻域；
      2 = 二环邻域；
      3 = 整 chart 内部节点（原始面边界 UV 节点锁定）。
    目标：overlap_px + λ_d·edge_stretch + λ_m·move_px，硬约束三角不翻面/不退化、节点留在原 chart bbox。
    每个 chart 独立处理，失败/无改善自动回滚保留原 UV；不改 chart 数。
    params 可传配置映射，关键字覆盖项兼容旧调用（由 normalize_relax_params 校验）。
    """
    cfg = normalize_relax_params(params, **overrides)
    V = np.asarray(V, float); VT0 = np.asarray(VT, float)
    VT = np.array(VT0, float, copy=True)
    F = np.asarray(F, dtype=object); FT = np.asarray(FT, dtype=object)
    res = cfg["res"]
    view = WV.weld_topology_view(V, VT0, F, FT, vertex_digits=4, uv_digits=4)
    ctx = dict(VT=VT, VT0=VT0, view=view, cfg=cfg, px=float(res) * float(res))
    chart_logs = []
    for ci, faces in enumerate(view["groups"]):
        st = _build_relax_chart(ctx, ci, faces)
        if st is None:
            continue
        _run_relax_sweeps(st, cfg)
        chart_logs.append(_finalize_relax_chart(st, ctx))
    before_px = round(sum(x["overlap_px_before"] for x in chart_logs), 3)
    after_px = round(sum(x["overlap_px_after"] for x in chart_logs), 3)
    log = dict(ring=int(cfg["ring"]), res=int(res), max_sweeps=int(cfg["max_sweeps"]),
               max_move_px_budget=float(cfg["max_move_px"]),
               charts_attempted=len(chart_logs),
               charts_accepted=sum(1 for x in chart_logs if x["accepted"]),
               charts_rejected=sum(1 for x in chart_logs if not x["accepted"]),
               overlap_px_before=before_px, overlap_px_after=after_px,
               overlap_reduction_pct=round(100.0 * (1.0 - after_px / max(before_px, 1e-30)), 2) if before_px else 0.0,
               charts=chart_logs)
    return VT, log

