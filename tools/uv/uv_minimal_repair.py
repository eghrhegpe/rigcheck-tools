# -*- coding: utf-8 -*-
"""uv_minimal_repair.py — 原 UV 最小干预修复原型（P0）。

原则：锁定未受影响的 chart/面，不整图重排、不拆分合法 chart；只处理
  1) 整岛负向（按 bbox 内镜像回正，保持 UV 面积/形状）；
  2) 局部翻面 / 零面积面（仅把坏面脱离为独立小岛并用既有 make_positive_face_uv 修正）。
重叠不做全局拆分：交由 uv_policy 按用途容差记录 WARN/风险区域，避免为 0.05% 微重叠破坏 573 岛结构。

用法:
    python3 tools/uv/uv_minimal_repair.py <in.obj> --out fixed.obj [--json out.json] [--res 2048]
"""
from __future__ import annotations
import argparse
import collections
import json
import os as _os
import sys as _sys
import numpy as np

_R = _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _R)
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from proc_io import write_json  # noqa: E402
from tools.uv import uv_legalize as LG  # noqa: E402
from core import uv_injectivity as inj  # noqa: E402
from tools.uv import uv_params as _uv_params  # noqa: E402
from tools.uv import uv_policy as POL  # noqa: E402
from core import uv_weld_view as WV  # noqa: E402
from core import uv_geom as _geom  # noqa: E402


def _face_degenerate(VT, F, FT, fi, zero_tol):
    ft = [int(t) for t in FT[int(fi)]]
    if len(ft) < 3:
        return True
    pts = np.asarray(VT, float)[ft]
    if abs(_polygon_signed_area(pts)) <= zero_tol:
        return True
    a0 = pts[0]
    for k in range(1, len(pts) - 1):
        a2 = (pts[k, 0] - a0[0]) * (pts[k + 1, 1] - a0[1]) - (pts[k, 1] - a0[1]) * (pts[k + 1, 0] - a0[0])
        if abs(0.5 * a2) <= zero_tol:
            return True
    return False


def _polygon_signed_area(pts):
    """多边形有符号面积单源：uv_geom.polygon_signed_area。"""
    return _geom.polygon_signed_area(pts)


def _fan_positive(pts, tol=1e-16):
    a0 = pts[0]
    for k in range(1, len(pts) - 1):
        a2 = (pts[k, 0] - a0[0]) * (pts[k + 1, 1] - a0[1]) - (pts[k, 1] - a0[1]) * (pts[k + 1, 0] - a0[0])
        if a2 <= tol:
            return False
    return True


def _fix_polygon_uv(uv, target_area, area_tol=1e-12):
    """修单个三角/多边形面的 UV 方向或退化。返回 (pts_new, shift)。

    shift != 0 表示把该面的 F/FT 同步循环旋转 shift 个角点（保持 V->UV 对应与绕序，只换扇区三角化起点，
    用于凹多边形：从某顶点出扇会出现一个负面积三角形被审计记为翻面）。
    """
    pts = np.asarray(uv, float).copy()
    n = len(pts)
    if n < 3:
        return pts, 0
    s = _polygon_signed_area(pts)
    if abs(s) > max(area_tol, 1e-16):
        if s < 0:
            lo, hi = float(pts[:, 0].min()), float(pts[:, 0].max())
            if hi - lo > 1e-12:
                pts[:, 0] = lo + hi - pts[:, 0]
            else:
                lo, hi = float(pts[:, 1].min()), float(pts[:, 1].max())
                pts[:, 1] = lo + hi - pts[:, 1]
            if _polygon_signed_area(pts) <= 0:
                pts = pts[::-1].copy(); s = -s
        if _fan_positive(pts, tol=max(area_tol, 1e-16)):
            return pts, 0
        for shift in range(1, n):
            cand = np.roll(pts, -shift, axis=0)
            if _fan_positive(cand, tol=max(area_tol, 1e-16)):
                return cand, shift
    # 退化或无法用换扇区修好的凹多边形：围绕质心生成等面积正 n 边形（逆时针）
    c = pts.mean(0)
    ta = max(float(target_area), 1e-10)
    R = (2.0 * ta / (n * np.sin(2.0 * np.pi / n))) ** 0.5
    R = min(R, 0.01)  # 退化面原 UV 不可用：补一个不超过画布 1% 的小正 n 边形
    c = np.clip(c, R, 1.0 - R)
    ang = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    return np.stack([c[0] + R * np.cos(ang), c[1] + R * np.sin(ang)], axis=1), 0


def _face_area3(V, F, fi):
    fv = [int(x) for x in F[int(fi)]]
    if len(fv) < 3:
        return 0.0
    V = np.asarray(V, float); p0 = V[fv[0]]; a = 0.0
    for k in range(1, len(fv) - 1):
        a += 0.5 * float(np.linalg.norm(np.cross(V[fv[k]] - p0, V[fv[k + 1]] - p0)))
    return a



def _chart_bbox(VT, F, FT, faces):
    ids = sorted({int(t) for fi in faces for t in FT[int(fi)]})
    pts = VT[ids]
    return float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())


def _bbox_hit(a, b, eps=1e-12):
    return not (a[2] <= b[0] + eps or b[2] <= a[0] + eps or a[3] <= b[1] + eps or b[3] <= a[1] + eps)


def _collides_target(VT, F, FT, groups, target, boxes=None, area_tol=1e-12):
    """target chart 是否与任何其他 chart 有正面积重叠（bbox 预筛 + 精确 SAT）。"""
    if boxes is None:
        boxes = [_chart_bbox(VT, F, FT, g) for g in groups]
    tb = boxes[target]
    ta = LG._chart_tris(VT, F, FT, groups[target])
    for oc, g in enumerate(groups):
        if oc == target or not _bbox_hit(tb, boxes[oc]):
            continue
        tc = LG._chart_tris(VT, F, FT, g)
        n, _s = LG._pair_overlap(ta, tc, area_tol=area_tol)
        if n:
            return True
    return False


def _local_nudge_chart(VT, F, FT, groups, target, res=2048, max_px=16, area_tol=1e-12,
                       allow_shrink=True):
    """局部顶点松弛第一阶段：小尺寸平移/微缩目标 chart，只做几像素级改动并全图精确避碰。"""
    VT = np.array(VT, float, copy=True)
    ids = sorted({int(t) for fi in groups[target] for t in FT[int(fi)]})
    pts = VT[ids]
    orig = pts.copy()
    boxes0 = [_chart_bbox(VT, F, FT, g) for g in groups]
    bb = boxes0[target]
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    for r in range(1, int(max_px) + 1):
        for dx, dy in sorted(dirs, key=lambda d: d[0] * d[0] + d[1] * d[1]):
            du, dv = dx * r / float(res), dy * r / float(res)
            if bb[0] + du < -1e-12 or bb[1] + dv < -1e-12 or bb[2] + du > 1.0 + 1e-12 or bb[3] + dv > 1.0 + 1e-12:
                continue
            VT[ids] = orig + np.array([du, dv])
            boxes = list(boxes0)
            boxes[target] = (bb[0] + du, bb[1] + dv, bb[2] + du, bb[3] + dv)
            if not _collides_target(VT, F, FT, groups, target, boxes=boxes, area_tol=area_tol):
                return VT, dict(action="relocate", target=int(target), delta=[float(du), float(dv)],
                                max_px_used=int(r), source="phase2_local_nudge")
    # 平移无解：局部微缩（保持质心；保证在画布内且不碰其他 chart）
    if not allow_shrink:
        VT[ids] = orig
        return VT, None
    ctr = orig.mean(0)
    for sc in (0.999, 0.995, 0.99, 0.98, 0.96, 0.94, 0.92, 0.9):
        cand = ctr + (orig - ctr) * sc
        if cand[:, 0].min() < -1e-12 or cand[:, 1].min() < -1e-12 or cand[:, 0].max() > 1.0 + 1e-12 or cand[:, 1].max() > 1.0 + 1e-12:
            continue
        VT[ids] = cand
        boxes = list(boxes0)
        cp = VT[ids]
        boxes[target] = (float(cp[:, 0].min()), float(cp[:, 1].min()), float(cp[:, 0].max()), float(cp[:, 1].max()))
        if not _collides_target(VT, F, FT, groups, target, boxes=boxes, area_tol=area_tol):
            return VT, dict(action="shrink", target=int(target), factor=float(sc),
                            max_px_used=0, source="phase2_local_shrink")
    VT[ids] = orig
    return VT, None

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


_MINIMAL_REPAIR_DEFAULTS = {
    "res": 2048, "area_tol": 1e-12, "zero_tol": 1e-12,
    "fix_neg_charts": True, "fix_local_flips": True, "fix_zero_area": True,
    "fix_cross_overlaps": True, "max_nudge_px": 16,
    "relax_self_ring": None, "max_relax_sweeps": 8, "max_relax_move_px": 2.0,
    "policy": "existing_uv_repair", "policy_overrides": None,
}


normalize_minimal_repair_params = _uv_params.make_param_normalizer(
    _MINIMAL_REPAIR_DEFAULTS, "minimal_repair_uv")


def _repair_local_bad_faces(ctx, VT2, cfg):
    """修局部翻面/零面积面：拆出坏面独立 VT，保留其余面与合法 chart。"""
    V, F, F_list, FT_list, groups, Vw, Fw, FTw, scale2 = ctx
    zero_tol, area_tol = cfg["zero_tol"], cfg["area_tol"]
    extra_vt = []
    fixed_faces = []
    for faces in groups:
        r = inj.audit_faces(Vw, VT2, Fw, FTw, faces, zero_tol=zero_tol, area_tol=area_tol,
                            include_pairs=False, compute_overlaps=False)
        bad = set()
        if cfg["fix_local_flips"]:
            bad.update(int(x) for x in r.get("canonical_flipped_face_ids", []))
        if cfg["fix_zero_area"]:
            for fi in faces:
                if _face_degenerate(VT2, F, FT_list, fi, zero_tol):
                    bad.add(int(fi))
        for fi in sorted(bad):
            ft = [int(t) for t in FT_list[fi]]
            if len(ft) < 3:
                continue
            uv = VT2[ft]
            a3 = _face_area3(V, F, fi)
            tgt = max(1e-10, a3 * scale2)
            uv_new, shift = _fix_polygon_uv(uv, target_area=tgt, area_tol=max(area_tol, zero_tol))
            base = len(VT2) + len(extra_vt)
            extra_vt.extend(uv_new.tolist())
            if shift:
                F_list[fi] = F_list[fi][shift:] + F_list[fi][:shift]
            FT_list[fi] = [base + k for k in range(len(ft))]
            fixed_faces.append(dict(face=int(fi), reason="flip" if int(fi) in set(r.get("canonical_flipped_face_ids", [])) else "degenerate",
                                    uv_before=[[round(float(x), 6), round(float(y), 6)] for x, y in uv],
                                    uv_after=[[round(float(x), 6), round(float(y), 6)] for x, y in uv_new]))
    if extra_vt:
        VT2 = np.vstack([VT2, np.asarray(extra_vt, float)])
    return VT2, fixed_faces


def _repair_unknown_cross_overlaps(ctx, cfg):
    """第二阶段：只处理策略判为 resolve_conflict 的未知跨岛重叠。"""
    V, VT2, F2, FT2, groups, rep_mid = ctx
    if not cfg["fix_cross_overlaps"]:
        return VT2, [], [], groups
    res, area_tol, max_nudge_px = cfg["res"], cfg["area_tol"], cfg["max_nudge_px"]
    overlap_fixes = []
    overlap_unresolved = []
    targets = []
    for d in rep_mid.get("defects", []):
        if d.get("kind") == "unknown_overlap" and d.get("action") == "resolve_conflict" and len(d.get("charts") or []) == 2:
            a, b = int(d["charts"][0]), int(d["charts"][1])
            targets.append((a, b))
    if targets:
        view2 = WV.weld_topology_view(V, VT2, F2, FT2, vertex_digits=4, uv_digits=4)
        groups2 = view2["groups"]
        for a, b in targets:
            if a >= len(groups2) or b >= len(groups2):
                continue
            # 先试无损小位移（两个方向都试），再试局部微缩；保护其余 chart 不动
            def _area(c):
                bb = _chart_bbox(VT2, F2, FT2, groups2[c]); return (bb[2] - bb[0]) * (bb[3] - bb[1])
            order = sorted([a, b], key=lambda c: (len(groups2[c]), _area(c)))
            fixed = False
            for allow_shrink in (False, True):
                for tgt in order:
                    VT_try, fix = _local_nudge_chart(VT2, F2, FT2, groups2, tgt, res=res,
                                                     max_px=max_nudge_px, area_tol=area_tol,
                                                     allow_shrink=allow_shrink)
                    if fix is None:
                        continue
                    boxes = [_chart_bbox(VT_try, F2, FT2, g) for g in groups2]
                    if not _collides_target(VT_try, F2, FT2, groups2, tgt, boxes=boxes, area_tol=area_tol):
                        VT2 = VT_try
                        fix["pair"] = [a, b]
                        overlap_fixes.append(fix)
                        fixed = True
                        break
                if fixed:
                    break
            if fixed:
                continue
            overlap_unresolved.append(dict(pair=[a, b], detail="局部平移/微缩无解，保留风险待约束重展或拆岛"))
        if overlap_fixes:
            view3 = WV.weld_topology_view(V, VT2, F2, FT2, vertex_digits=4, uv_digits=4)
            groups = view3["groups"]
    return VT2, overlap_fixes, overlap_unresolved, groups


def minimal_repair_uv(V, VT, F, FT, params=None, **overrides):
    """返回 dict(V, VT, FT, log, facts_before, facts_after, relations, policy_report)。

    params 可传配置映射，关键字覆盖项仍兼容旧调用（由 normalize_minimal_repair_params 校验）。
    """
    cfg = normalize_minimal_repair_params(params, **overrides)
    res, area_tol, zero_tol = cfg["res"], cfg["area_tol"], cfg["zero_tol"]
    policy, policy_overrides = cfg["policy"], cfg["policy_overrides"]
    V = np.asarray(V, float); VT = np.asarray(VT, float)
    F = np.asarray(F, dtype=object); FT = np.asarray(FT, dtype=object)
    facts0 = POL.measure_uv_facts(V, VT, F, FT, res=res, area_tol=area_tol, zero_tol=zero_tol)
    view0 = facts0["_view"]
    groups0 = view0["groups"]

    VT2 = np.array(VT, float, copy=True)
    mirrored = []
    if cfg["fix_neg_charts"] and facts0["whole_negative_charts"] > 0:
        VT2, mirrored = LG.canonicalize_whole_negative_charts(V, VT2, F, FT, groups=groups0)

    # 修坏面前重新建立视图（整岛回正只改 UV 坐标，不改拓扑分组）
    view = WV.weld_topology_view(V, VT2, F, FT, vertex_digits=4, uv_digits=4)
    Fw = view["Fw"]; FTw = view["FT_orig"]; Vw = view["Vw"]; groups = view["groups"]

    # 全局 UV/3D 面积尺度（用于给零面积面补一个合理目标面积）
    sum_uv = 0.0; sum_3d = 0.0
    for fi in range(len(F)):
        ft = [int(t) for t in FT[fi]]
        if len(ft) >= 3:
            pts = VT2[ft]
            for k in range(1, len(pts) - 1):
                sum_uv += 0.5 * abs((pts[k, 0] - pts[0, 0]) * (pts[k + 1, 1] - pts[0, 1])
                                    - (pts[k, 1] - pts[0, 1]) * (pts[k + 1, 0] - pts[0, 0]))
        sum_3d += _face_area3(V, F, fi)
    scale2 = (sum_uv / sum_3d) if sum_3d > 1e-18 else 1.0

    FT_list = [[int(t) for t in row] for row in FT]
    F_list = [[int(v) for v in row] for row in F]
    VT2, fixed_faces = _repair_local_bad_faces(
        (V, F, F_list, FT_list, groups, Vw, Fw, FTw, scale2), VT2, cfg)
    FT2 = np.array(FT_list, dtype=object)
    F2 = np.array(F_list, dtype=object)

    facts_mid = POL.measure_uv_facts(V, VT2, F2, FT2, res=res, area_tol=area_tol, zero_tol=zero_tol)
    rel_mid = POL.classify_uv_relations(facts_mid)
    rep_mid = POL.evaluate_uv_policy(facts_mid, rel_mid, policy=policy, res=res, **(policy_overrides or {}))
    VT2, overlap_fixes, overlap_unresolved, groups = _repair_unknown_cross_overlaps(
        (V, VT2, F2, FT2, groups, rep_mid), cfg)

    relax_log = None
    if cfg["relax_self_ring"] is not None:
        # 第三阶段（可选）：约束局部 UV 松弛，只动重叠局部邻域，不新增岛
        VT2, relax_log = relax_self_overlaps(
            V, VT2, F2, FT2, res=res, ring=int(cfg["relax_self_ring"]),
            max_sweeps=cfg["max_relax_sweeps"], max_move_px=cfg["max_relax_move_px"],
            area_tol=area_tol, zero_tol=zero_tol)
        view4 = WV.weld_topology_view(V, VT2, F2, FT2, vertex_digits=4, uv_digits=4)
        groups = view4["groups"]

    facts1 = POL.measure_uv_facts(V, VT2, F2, FT2, res=res, area_tol=area_tol, zero_tol=zero_tol)
    rel = POL.classify_uv_relations(facts1)
    rep = POL.evaluate_uv_policy(facts1, rel, policy=policy, res=res, **(policy_overrides or {}))
    log = dict(
        res=int(res), area_tol=float(area_tol), zero_tol=float(zero_tol),
        charts_before=int(facts0["charts"]), charts_after=int(facts1["charts"]),
        charts_delta=int(facts1["charts"] - facts0["charts"]),
        mirrored_charts=int(len(mirrored)), fixed_faces=int(len(fixed_faces)),
        fixed_flip_faces=int(sum(1 for x in fixed_faces if x["reason"] == "flip")),
        fixed_degenerate_faces=int(sum(1 for x in fixed_faces if x["reason"] == "degenerate")),
        policy=policy, verdict=rep["verdict"],
        overlap_fixes=overlap_fixes, overlap_unresolved=overlap_unresolved,
        relax=relax_log,
        overlap_frac_self=round(float(facts1["self_overlap_area"]) / max(1e-18, sum(abs(LG._chart_signed_uv_area(VT2, F2, FT2, g)) for g in groups)), 8),
        residual_self_overlap_px=round(float(facts1["self_overlap_area"] * res * res), 2),
        residual_self_overlap_px_4k=round(float(facts1["self_overlap_area"] * 4096 * 4096), 2),
        residual_cross_overlap_px=round(float(facts1["cross_chart_area"] * res * res), 2),
        fixed_face_details=fixed_faces[:20],
        note="只修整岛负向+局部翻面/零面积坏面；未整图重排、未拆分合法 chart；重叠作为风险区域保留。",
    )
    return dict(V=V, VT=VT2, F=F2, FT=FT2, log=log,
                facts_before=facts0["_facts_public"], facts_after=facts1["_facts_public"],
                relations=rel, policy_report=rep)


def main(argv=None):
    ap = argparse.ArgumentParser(description="原 UV 最小干预修复（不整图重排）")
    ap.add_argument("obj")
    ap.add_argument("--out", default="", help="输出修复后 OBJ（不填则不写）")
    ap.add_argument("--json", default="")
    ap.add_argument("--res", type=int, default=2048)
    ap.add_argument("--policy", default="existing_uv_repair", choices=sorted(POL.POLICIES))
    ap.add_argument("--self-overlap-budget-px", type=float, default=None)
    ap.add_argument("--no-cross-overlap-fix", action="store_true")
    ap.add_argument("--max-nudge-px", type=int, default=16)
    ap.add_argument("--relax-ring", type=int, default=None, choices=[0, 1, 2, 3],
                    help="可选：对残余自交做受约束局部松弛（0=仅重叠顶点 1/2=环邻域 3=整 chart 内部锁边界）")
    ap.add_argument("--max-relax-sweeps", type=int, default=8)
    ap.add_argument("--max-relax-move-px", type=float, default=2.0)
    a = ap.parse_args(argv)
    from core.cli import require_input_file
    if not require_input_file(a.obj, "输入 OBJ"):
        return 2
    from core import uv_semantic_core as core
    V, VT, F, FT = core.load_obj(a.obj)
    ov = {}
    if a.self_overlap_budget_px is not None:
        ov["self_overlap_px_budget"] = float(a.self_overlap_budget_px)
    r = minimal_repair_uv(V, VT, F, FT, res=a.res, policy=a.policy, policy_overrides=ov,
                          fix_cross_overlaps=not a.no_cross_overlap_fix, max_nudge_px=a.max_nudge_px,
                          relax_self_ring=a.relax_ring, max_relax_sweeps=a.max_relax_sweeps,
                          max_relax_move_px=a.max_relax_move_px)
    if a.out:
        LG.write_uv_obj_preserving(a.obj, a.out, r["V"], r["VT"], r["F"], r["FT"], V, F)
    if a.json:
        write_json(a.json, dict(log=r["log"], facts_before=r["facts_before"],
                                facts_after=r["facts_after"], relations=r["relations"],
                                policy_report=r["policy_report"]))
    L = r["log"]
    print("UVMIN %s charts %d->%d mirrored=%d fixed_faces=%d (flip=%d deg=%d) overlap_fixes=%d unresolved=%d verdict=%s residual_self_px=%.1f residual_cross_px=%.2f" % (
        _os.path.basename(a.obj), L["charts_before"], L["charts_after"], L["mirrored_charts"],
        L["fixed_faces"], L["fixed_flip_faces"], L["fixed_degenerate_faces"], len(L.get("overlap_fixes", [])),
        len(L.get("overlap_unresolved", [])), L["verdict"], L["residual_self_overlap_px"],
        L.get("residual_cross_overlap_px", 0.0)))
    return 0 if L["verdict"] == "PASS" else (2 if L["verdict"] == "WARN" else 1)


if __name__ == "__main__":
    raise SystemExit(main())
