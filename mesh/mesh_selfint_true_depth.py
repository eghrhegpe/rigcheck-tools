#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mesh_selfint_true_depth.py — 自交对「真穿透深度」重测（只读，纯 Python）

## 为什么有这一件

`self_intersect` 的 `depth` 是「顶点到对面三角所在平面的有符号距离」双向取绝对值最大
（= max(pen, out)）：它把「扎进对方体内」(pen) 与「从对方平面向外凸出」(out) 混在一个数里，
又受粗三角面的平面放大。2026-12-16 特莉波卡白模实测：旧口径预过滤的 892 对跨件 >5 mm 里
真穿透（顶点在对方壳内、到壳面最近距离）>5 mm 的只有 409 对——袜口 142 个顶点只有 2 个
真陷进腿面；而放开候选到 all_cross（5879 对）后，去重埋点（顶点×目标壳）>5 mm 有 301 个、
>13 mm 有 64 个（旧预过滤只捞到 145 / 11）。本工具把「顶点到对面三角平面」换成
「顶点到对方壳面的最近距离 + 绕数判内外」，并保留旧口径逐对对照。

## 口径（v2：候选召回改为 all_cross，按去重埋点报缺陷）

- 候选对（`--candidates all_cross`，默认）= `self_intersect` 证据里所有跨件、有对面三角形的对；
  `--candidates old_gt_line` 才只看旧口径 depth_mm > `--line-mm` 的对（= 2026-12-16 首版探针口径，
  会漏深埋顶点：v3 实测旧预过滤 892 对只捞到去重 >13 mm 埋点 11 个，all_cross 5879 对捞到 64 个）。
  加 `--include-same` 也收同件自卷对。
- **缺陷数看 `buried_w`，不看 pair 数**：一个深埋顶点会与对方壳上多个三角成对，pair 计数有扇出
  （v3：>13 mm 280 对 vs 去重 64 个顶点×壳）。`buried_w.gt` = 按 (顶点, 目标壳) 去重、取最大距离后
  超 `--thresholds` 的个数；`by_target_shell` 只数 > 最小阈值；面心/边中点（vertex 为空）不参与去重。
- 每个候选面取顶点（默认 6 个：两面各 3 顶点）对「对方所属件」的壳面测最近距离；
  `--samples full` 追加每面的面心与三条边中点（每面 7 个采样点）。
- 壳水密性审计：`shell_audit` 报每件边界边/非流形边数；非水密壳上绕数/奇偶只是近似
  （v3 85 件里 63 件有边界边；64 个深埋点中奇偶同判 61/64、法线同判 64/64）。
- 内外：默认 `winding`（广义绕数 w > 0.5，对非水密壳平滑）；同时输出 `parity`（射线奇偶）
  与法线符号两列对照。`true_depth_mm` 默认 = 绕数口径；`--inside parity` 可切主口径。
- 壳面 = 与顶点所属件不同的「对方件」全部三角（`vertex_comp` 连通件号，多数票归属）。
- 旧数值字段的零保留供兼容；未纳入候选或没有量到正深度时，`depth_measurement.sampled_max_mm`
  为 null。候选完整不是全模型深度覆盖；`--check-buried-sheets` 可交叉检查 S3 已检出的开放片埋入。
  抽到的最大深度不代表全局最大深度。
- `--buried-sheet-depth-fallback` 隐含面积对照。只对常规采样没有正深度且面积已超线的件对，补测可信闭壳
  内的面积样点。每次最多补 8 个件对，输出独立的 `area_depth_fallback` 字段，不改 S3、候选统计或退出码。
- 模型单位按米：obj 坐标 ×1000 = mm（与 si_split / g1gate 同口径）。

## 证据资格

复用 `--si-json` 时须有与 OBJ 匹配的 `src_sha16` 才有统计资格；旧报告无指纹只能诊断。
候选预算溢出、上游证据截断或本地限对都会列出原因，部分读数不代表已经测完。

## 用法

    python _rigcheck/mesh/mesh_selfint_true_depth.py <x.obj> --outdir OUT [--line-mm 5]
        [--thresholds 5,13] [--samples vertices|full] [--inside winding|parity]
        [--include-same] [--audit] [--si-json pre.json] [--max-pairs N]
        [--candidates all_cross|old_gt_line] [--classify-visible]
        [--vis-dirs 64] [--boundary-near-mm 20] [--check-buried-sheets] [--buried-sheet-depth-fallback]

输出到 `--outdir`（默认 `<obj 同目录>/selfint_true_depth/`）：
    true_depth_pairs.csv    每对一行（新旧口径 + pen/out + 绕数/奇偶/法线）
    true_depth_vertices.csv 每个采样点一行（距离/绕数/奇偶/法线）
    true_depth_summary.json 计数、阈值线、审计（--audit）、指纹（src_sha16 + rev）
    buried_vertices.csv    去重埋入点清单（顶点/源件/目标壳/距离/绕数/奇偶/法线/坐标 mm，按深度降序）；
                           --classify-visible 追加 visible/n_faces/n_visible_faces/vis_dirs/vis_frac/boundary_mm
                           （源件邻接面 --vis-dirs 向射线外露，默认 64；强外露 = vis_frac≥0.15，
                           strong_exposed 再排除离目标壳边界 ≤20 mm 的开口漏光；水密壳 boundary_mm 留空）
"""
from __future__ import annotations

from proc_io import read_json  # noqa: E402

import collections
import csv
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
for _p in (_ROOT, _HERE, os.path.join(_ROOT, "part")):
    if _p not in sys.path:
        sys.path.insert(0, _p)
if os.path.join(_ROOT, "part") not in sys.path:
    sys.path.insert(0, os.path.join(_ROOT, "part"))

from proc_io import write_json  # noqa: E402
from core.cli import parse_probe_args as parse_kv_argv
from paths_hash import sha16_file as _sha16  # noqa: E402

import numpy as np

from core import si_geom

TOOL = "selfint_true_depth"
REV = 5
AREA_DEPTH_MAX_PAIRS = 8
DEFAULT_LINE_MM = 5.0
DEFAULT_THRESHOLDS = (5.0, 13.0)



def _samples_of_tri(tri_pts, mode):
    """一个三角的采样点：顶点（3）或顶点+面心+边中点（7）。返回 [(tag, point)]。"""
    out = [("v%d" % k, tri_pts[k]) for k in range(3)]
    if mode == "full":
        out.append(("centroid", tri_pts.mean(axis=0)))
        for k in range(3):
            out.append(("m%d%d" % (k, (k + 1) % 3), 0.5 * (tri_pts[k] + tri_pts[(k + 1) % 3])))
    return out


def shell_audit(tris, tri_part):
    """各件壳的水密性：边界边（只被 1 个面用）与非流形边（>2 个面共用）数。

    广义绕数在闭合壳上严格取 0/1；开壳（缺面/破洞）或非流形边的壳只能近似，
    读数要打「绕数不可靠」标记；奇偶口径对开壳同样不严格。
    """
    shells = {}
    for part in sorted(set(int(x) for x in tri_part.tolist())):
        if part < 0:
            continue
        T = tris[tri_part == part]
        edges = {}
        for tri in T:
            a, b, c = int(tri[0]), int(tri[1]), int(tri[2])
            for u, v in ((a, b), (b, c), (c, a)):
                key = (u, v) if u < v else (v, u)
                edges[key] = edges.get(key, 0) + 1
        bnd = sum(1 for n in edges.values() if n == 1)
        nm = sum(1 for n in edges.values() if n > 2)
        if bnd or nm:
            shells[str(part)] = dict(faces=int(len(T)), boundary_edges=int(bnd), nonmanifold_edges=int(nm))
    return dict(n_parts=int(sum(1 for x in set(int(x) for x in tri_part.tolist()) if x >= 0)),
                all_watertight=not shells, nonwatertight=shells)


CANDIDATE_MODES = ("all_cross", "old_gt_line")
CANDIDATE_RULE = ("all_cross: 收 si 证据里全部有对面三角形的跨件对（默认，完整候选集）；"
                  "old_gt_line: 只看旧平面口径 depth_rel×diag > line_mm 的对（显式预过滤，会漏深埋点，不进正式统计）")


def collect_candidates(si, tri_part, line_mm, include_same=False, candidate_mode="all_cross"):
    """把 si 证据转成候选对列表。

    candidate_mode:
      · all_cross（默认，固定口径）：si 证据里所有有对面三角形的跨件对，不管旧口径深度；
      · old_gt_line（显式预过滤）：只要旧口径 depth_rel×diag > line_mm 的跨件对，必须显式传参。
    返回 (pairs, meta)。meta 记候选生成模式、过滤前后数量、是否完整候选集；
    old_below_line = 被 all_cross 收进来但旧口径 ≤ line 的对数。
    """
    if candidate_mode not in CANDIDATE_MODES:
        raise ValueError("candidate_mode 只认 all_cross / old_gt_line")
    diag_mm = float(si.get("diag", 0.0)) * 1000.0
    evidence = si.get("evidence") or []
    incomplete = [key for key in ("evidence_truncated", "candidate_overflow",
                                   "unprocessed_pairs", "evidence_defect_count") if si.get(key)]
    if "unique_intersections" in si and len(evidence) != si["unique_intersections"] + si.get("degenerate_faces", 0):
        incomplete.append("evidence_count_mismatch")
    if candidate_mode != "all_cross":
        incomplete.append("candidate_prefilter")
    pairs = []
    below = 0
    n_missing = 0
    n_same = 0
    for e in evidence:
        if e.get("face_b") is None or e.get("depth_rel") is None:
            n_missing += 1
            continue
        dmm = float(e["depth_rel"]) * diag_mm
        fa, fb = int(e["face_a"]), int(e["face_b"])
        pa, pb = int(tri_part[fa]), int(tri_part[fb])
        if pa < 0 or pb < 0:
            continue
        if (not include_same) and pa == pb:
            n_same += 1
            continue
        if candidate_mode == "old_gt_line" and dmm <= line_mm:
            continue
        if dmm <= line_mm:
            below += 1
        pos = e.get("position")
        pairs.append(dict(face_a=fa, face_b=fb, part_a=pa, part_b=pb,
                          old_depth_mm=dmm,
                          pen_depth_mm=float(e.get("pen_depth") or 0.0) * 1000.0,
                          out_depth_mm=float(e.get("out_depth") or 0.0) * 1000.0,
                          position_mm=[1000.0 * float(x) for x in pos] if pos else None))
    meta = dict(candidate_mode=candidate_mode,
                filter_declared=bool(candidate_mode != "all_cross"),
                filter_rule=("depth_rel*diag_mm > line_mm" if candidate_mode == "old_gt_line" else "none"),
                evidence_total=int(len(si.get("evidence") or [])),
                candidates_before_filter=int(len(si.get("evidence") or []) - n_missing - n_same),
                candidates_eligible=int(len(si.get("evidence") or []) - n_missing - n_same),
                candidates_after_filter=int(len(pairs)),
                same_part_excluded=int(n_same), missing_face_or_depth=int(n_missing),
                incomplete_reasons=incomplete, complete=not incomplete, old_below_line=int(below))
    return pairs, meta


def measure_pairs(V, tris, tri_part, pairs, *, samples="vertices", inside_mode="winding",
                  chunk=None, progress=None, cache_out=None, warm_cache=None,
                  stale_verts=None, stale_targets=None, cache_stats=None):
    """对候选对列表测真深度（两阶段：按目标壳批量求值 → 按原顺序组装）。

    pairs: list[dict(face_a, face_b, part_a, part_b, old_depth_mm, ...)]
    返回 (rows, vertex_rows, diag)。rows 每对一行；vertex_rows 每采样点一行。

    优化（数值与逐点口径一致）：先把所有 (采样点, 目标壳) 查询去重收集，按目标壳
    分组后用 `si_geom` 的批量 closest_dists / winding_numbers / ray_parity_inside
    一次算一批；最后按 pairs / sides / tags 原顺序写回。批量大小由 si_geom 按
    「点×三角」元素预算自适应。

    试件复用：`cache_out` 收集本次 (顶点,目标壳) 结果；下次（同模试件）传 `warm_cache`
    并给 `stale_verts`（位移过的顶点）与 `stale_targets`（几何变了的壳），未失效的
    顶点查询直接命中缓存（两者都未变的查询结果与重算完全一致）。
    """
    shells = {p: tris[tri_part == p] for p in sorted(set(tri_part.tolist())) if p >= 0}
    first = {}      # (pair_idx, side) -> face
    # ── 阶段 1：收集查询（去重 key = 顶点×目标壳，或 坐标×目标壳）────────────────
    queries = {}    # key -> [target, point]
    rec_plan = collections.defaultdict(list)   # pair_idx -> [(side, tag, vid, target, key)]
    for i, p in enumerate(pairs):
        fa, fb = int(p["face_a"]), int(p["face_b"])
        pa, pb = int(p["part_a"]), int(p["part_b"])
        for side, face, target in (("a", fa, pb), ("b", fb, pa)):
            if target not in shells:
                continue
            tpts = V[tris[face]]
            for tag, pt in _samples_of_tri(tpts, samples):
                if tag.startswith("v"):
                    vi = int(tris[face][int(tag[1:])])
                    vid = vi
                    key = ("v", vi, target)
                else:
                    vid = ""
                    key = ("p", target, float(pt[0]), float(pt[1]), float(pt[2]))
                if key not in queries:
                    queries[key] = (target, pt)
                rec_plan[i].append((side, tag, vid, target, key))
    # ── 阶段 2：按目标壳批量求值 ────────────────────────────────────────────
    by_target = collections.defaultdict(list)
    for key, (target, pt) in queries.items():
        by_target[target].append((key, pt))
    cache = {}
    stale_v = set() if stale_verts is None else set(int(x) for x in stale_verts)
    stale_t = set() if stale_targets is None else set(int(x) for x in stale_targets)
    for target, items in by_target.items():
        T = shells[target]
        if warm_cache is not None and target not in stale_t:
            hit = [it for it in items if it[0][0] == "v" and it[0][1] not in stale_v
                   and it[0] in warm_cache]
            for key, _pt in hit:
                cache[key] = warm_cache[key]
            items = [it for it in items if it[0] not in cache]
            if cache_stats is not None:
                cache_stats["hits"] = int(cache_stats.get("hits", 0)) + len(hit)
                cache_stats["misses"] = int(cache_stats.get("misses", 0)) + len(items)
        elif cache_stats is not None:
            cache_stats["misses"] = int(cache_stats.get("misses", 0)) + len(items)
        if not items:
            continue
        P = np.stack([pt for _, pt in items])
        kw = {} if chunk is None else {"chunk": int(chunk)}
        d, j, q, n = si_geom.closest_dists(P, V, T, **kw)
        w = si_geom.winding_numbers(P, V, T, **kw)
        inr = si_geom.ray_parity_inside(P, V, T, **kw)
        inn = ((P - q) * n).sum(1) < 0
        for k, (key, _pt) in enumerate(items):
            cache[key] = (float(d[k]), float(w[k]), bool(inr[k]), bool(inn[k]))
    if cache_out is not None:
        cache_out.update(cache)
    # ── 阶段 3：按原顺序组装（每对 / 每采样点一行）──────────────────────────
    rows = []
    vrows = []
    for i, p in enumerate(pairs):
        fa, fb = int(p["face_a"]), int(p["face_b"])
        pa, pb = int(p["part_a"]), int(p["part_b"])
        rec = dict(pair=i, part_a=pa, part_b=pb, face_a=fa, face_b=fb,
                   old_depth_mm=round(float(p["old_depth_mm"]), 3),
                   pen_depth_mm=round(float(p.get("pen_depth_mm", 0.0)), 3),
                   out_depth_mm=round(float(p.get("out_depth_mm", 0.0)), 3))
        agg = {"a": [], "b": []}
        for side, tag, vid, target, key in rec_plan.get(i, []):
            d_m, w, inr, inn = cache[key]
            agg[side].append((d_m * 1000.0, w, inr, inn))
            vrows.append(dict(pair=i, side=side, tag=tag, vertex=vid, part_other=target,
                              dist_mm=round(d_m * 1000.0, 3), winding=round(w, 4),
                              inside_w=bool(w > 0.5), inside_p=bool(inr), inside_n=bool(inn)))
        allv = agg["a"] + agg["b"]
        # 主口径：绕数（默认）或奇偶；另一口径也报，便于对照
        cw = [d for d, w, _, _ in allv if w > 0.5]
        cp = [d for d, _, r, _ in allv if r]
        cn = [d for d, _, _, n_ in allv if n_]
        rec["true_depth_w_mm"] = round(max(cw) if cw else 0.0, 3)
        rec["true_depth_p_mm"] = round(max(cp) if cp else 0.0, 3)
        rec["true_depth_n_mm"] = round(max(cn) if cn else 0.0, 3)
        rec["true_depth_mm"] = rec["true_depth_w_mm"] if inside_mode == "winding" else rec["true_depth_p_mm"]
        rec["n_inside_w"] = len(cw)
        rec["n_inside_p"] = len(cp)
        rec["n_samples"] = len(allv)
        if p.get("position_mm"):
            rec["px_mm"], rec["py_mm"], rec["pz_mm"] = [round(x, 2) for x in p["position_mm"]]
        rows.append(rec)
        if progress and (i + 1) % 100 == 0:
            progress(i + 1, len(pairs))
    return rows, vrows


def _counts(vals, thresholds):
    return {("%g" % t): int(sum(1 for v in vals if v > t)) for t in thresholds}


def buried_table(vrows, V, vpart, inside_key="inside_w"):
    """去重后的埋入点清单：按 (顶点, 目标壳) 取最大距离那一行，带源件号与坐标（mm）。

    vpart: 顶点→件号数组（vertex_comp）；V 用模型单位，导出坐标 ×1000 = mm。
    """
    best = {}
    for r in vrows:
        if not r.get("vertex") or not r.get(inside_key):
            continue
        vi = int(r["vertex"])
        tgt = int(r["part_other"])
        key = (vi, tgt)
        d = float(r["dist_mm"])
        if key not in best or d > float(best[key]["dist_mm"]):
            best[key] = r
    out = []
    for (vi, tgt), r in best.items():
        sp = int(vpart[vi]) if vi < len(vpart) else -1
        xyz = (V[vi] * 1000.0) if vi < len(V) else np.zeros(3)
        out.append(dict(vertex=vi, source_part=sp, target_shell=tgt,
                        dist_mm=round(float(r["dist_mm"]), 3),
                        winding=round(float(r["winding"]), 4),
                        inside_p=bool(r.get("inside_p")), inside_n=bool(r.get("inside_n")),
                        x_mm=round(float(xyz[0]), 1), y_mm=round(float(xyz[1]), 1),
                        z_mm=round(float(xyz[2]), 1)))
    out.sort(key=lambda x: -x["dist_mm"])
    return out


def buried_vertices(vrows, thresholds=(5.0, 13.0), inside_key="inside_w", vpart=None):
    """按「(顶点, 目标壳)」去重的埋入统计。

    pair 级计数有扇出：一个深埋顶点会与目标壳上多个三角成对，报「多少对」会放大；
    缺陷本体是「哪个顶点埋进哪个壳多深」。顶点采样按 (vertex, part_other) 去重取最大
    距离；非顶点采样（full 的面心/边中点，vertex 为空）按 (pair, side, tag, part_other)
    各自独立，不参与去重合并。给了 vpart（顶点→件号）时另出 by_source_target（仅 >最小阈值）。
    """
    best = {}
    target_of = {}
    vert_of = {}
    for r in vrows:
        if not r.get(inside_key):
            continue
        d = float(r["dist_mm"])
        tgt = int(r["part_other"])
        if r.get("vertex"):
            key = ("v", str(r["vertex"]), tgt)
            vert_of[key] = int(r["vertex"])
        else:
            key = ("s", int(r["pair"]), r.get("side"), r.get("tag"), tgt)
        target_of[key] = tgt
        if key not in best or d > best[key]:
            best[key] = d
    vals = list(best.values())
    lo = float(min(thresholds)) if thresholds else 0.0
    above = [k for k, d in best.items() if d > lo]
    by_st = {}
    if vpart is not None:
        cnt = collections.Counter()
        for k in above:
            if k[0] == "v":
                vi = vert_of[k]
                sp = int(vpart[vi]) if vi < len(vpart) else -1
                cnt["%d->%d" % (sp, target_of[k])] += 1
        by_st = {kk: int(v) for kk, v in cnt.most_common()}
    return dict(unique_above_lo=len(above), gt=_counts(vals, thresholds),
                max_mm=round(max(vals), 3) if vals else 0.0,
                by_target_shell={str(k): int(v) for k, v in collections.Counter(
                    target_of[k] for k in above).most_common()},
                by_source_target=by_st,
                note="按 (顶点,目标壳) 去重取最大距离；gt 为各阈值计数；by_target_shell/by_source_target 只数 >最小阈值；"
                     "vertex 为空的面心/边中点不参与去重")


def boundary_edge_distance_mm(points_mm, targets, V, tris, tri_part):
    """点到目标壳边界边（壳内只出现一次的无向边）的最近距离 mm；水密壳返回 None。

    points_mm: (K,3) mm；targets: 与 points 等长的壳号序列。按壳分组只构建一次边界边。
    """
    need = sorted({int(t) for t in targets})
    segs = {}
    Vmm = np.asarray(V, dtype=np.float64) * 1000.0
    for p in need:
        sel = np.where(np.asarray(tri_part) == int(p))[0]
        cnt = collections.Counter()
        for fi in sel:
            t = tris[fi]
            for a, b in ((int(t[0]), int(t[1])), (int(t[1]), int(t[2])), (int(t[2]), int(t[0]))):
                cnt[(a, b) if a < b else (b, a)] += 1
        be = [e for e, c in cnt.items() if c == 1]
        if be:
            idx = np.asarray(be, dtype=np.int64)
            segs[p] = (Vmm[idx[:, 0]], Vmm[idx[:, 1]])
        else:
            segs[p] = None
    out = []
    for k in range(len(points_mm)):
        sg = segs.get(int(targets[k]))
        if sg is None:
            out.append(None)
            continue
        A, B = sg
        P = np.asarray(points_mm[k], dtype=np.float64)
        AB = B - A
        t = np.clip(((P - A) * AB).sum(1) / ((AB * AB).sum(1) + 1e-18), 0.0, 1.0)
        Q = A + t[:, None] * AB
        out.append(float(np.sqrt(((Q - P) ** 2).sum(1).min())))
    return out


def annotate_buried_visibility(brows, V, tris, tri_part, dirs_n=64, eps=1e-4, min_dist=5.0,
                               boundary_near_mm=20.0):
    """给埋入深度 > min_dist 的埋点标注「源件上邻接面是否外露」（球面 dirs_n 向射线，BVH）。

    外露判定与 `selfint_visibility` 同口径：任一方向第一命中为该面即外露；顶点只要有一个
    邻接面外露就记 visible=True，并记 `vis_dirs`（最外露面可见方向数）、`vis_frac`
    （= vis_dirs/dirs_n，默认 64 向；强外露阈值 0.15 ≈ 10/64），以及埋点到目标壳最近
    边界边的距离 `boundary_mm`（水密壳留空）。其余行不填，不参与计数。
    """
    from mesh import mesh_selfint_visibility as SV
    need_v = {int(r["vertex"]) for r in brows if float(r["dist_mm"]) > float(min_dist)}
    if not need_v:
        return brows
    vfaces = collections.defaultdict(list)
    for fi, tri in enumerate(tris):
        for v in (int(tri[0]), int(tri[1]), int(tri[2])):
            if v in need_v:
                vfaces[v].append(fi)
    need_f = set()
    vf = {}
    for r in brows:
        if float(r["dist_mm"]) <= float(min_dist):
            continue
        vi, sp = int(r["vertex"]), int(r["source_part"])
        fs = [f for f in vfaces.get(vi, []) if int(tri_part[f]) == sp] or list(vfaces.get(vi, []))
        vf[(vi, sp)] = fs
        need_f.update(fs)
    if not need_f:
        return brows
    diag = float(np.linalg.norm(V.max(axis=0) - V.min(axis=0)))
    R = 1.1 * diag if diag > 0 else 1.0
    dirs = si_geom.sphere_dirs(int(dirs_n))
    prep = si_geom.ray_prep(V, tris)
    fl = sorted(need_f)
    vis = SV.visible_faces(V, tris, fl, dirs, R, eps=eps, prep=prep)
    fcount = {f: int(vis[k].sum()) for k, f in enumerate(fl)}
    rows_sel = [r for r in brows if float(r["dist_mm"]) > float(min_dist)]
    pts_mm = [[float(r["x_mm"]), float(r["y_mm"]), float(r["z_mm"])] for r in rows_sel]
    bd = boundary_edge_distance_mm(pts_mm, [int(r["target_shell"]) for r in rows_sel],
                                   V, tris, tri_part)
    for r, d in zip(rows_sel, bd):
        vi, sp = int(r["vertex"]), int(r["source_part"])
        fs = vf.get((vi, sp), [])
        nseen = int(sum(1 for f in fs if fcount.get(f, 0) > 0))
        cnt = max((fcount.get(f, 0) for f in fs), default=0)
        r["n_faces"] = len(fs)
        r["n_visible_faces"] = nseen
        r["visible"] = bool(cnt > 0)
        r["vis_dirs"] = int(cnt)
        r["vis_frac"] = round(cnt / float(max(1, len(dirs))), 3)
        r["boundary_mm"] = None if d is None else round(float(d), 2)
        near = d is not None and float(d) <= float(boundary_near_mm)
        # 采样状态只陈述「这组方向里有没有命中」，不写成绝对可见/不可见
        r["visibility_status"] = "sampled_visible" if r["visible"] else "sampled_hidden"
        r["sampling_directions"] = int(len(dirs))
        r["boundary_ambiguous"] = bool(near)
        r["opening_excluded"] = bool(r["visible"] and near)
        r["convergence_status"] = "single_density"
    return brows


def audit_winding(vrows, thresholds=(5.0, 13.0)):
    """绕数阈值敏感性：每对取 w>t 的采样点最大距离（按对汇总）。"""
    bypair = collections.defaultdict(list)
    for r in vrows:
        bypair[r["pair"]].append((r["dist_mm"], r["winding"]))
    out = {}
    for t in (0.5, 0.75, 0.9, 0.99, 1.0):
        ds = []
        for pid, vs in bypair.items():
            c = [d for d, w in vs if w > t]
            ds.append(max(c) if c else 0.0)
        out["w>%.2f" % t] = {"gt": _counts(ds, thresholds), "max_mm": round(max(ds) if ds else 0.0, 3)}
    return out


def check_invariants(summ, brows, thresholds):
    """统计口径自校验：守恒、子集、单调；任一失败即拒绝出报告。"""
    failed = []
    bw = summ.get("buried_w") or {}
    vis = bw.get("visibility_gt") or {}
    for t in thresholds:
        k = "%g" % t
        n_expect = int(sum(1 for r in brows if float(r["dist_mm"]) > float(t)))
        c = vis.get(k) or {}
        if int(c.get("total", -1)) != n_expect:
            failed.append("total[%s]=%s != 行数 %d" % (k, c.get("total"), n_expect))
        if int(c.get("visible", 0)) + int(c.get("hidden", 0)) + int(c.get("undetermined", 0)) != int(c.get("total", -1)):
            failed.append("visible+hidden+undetermined != total [%s]" % k)
        if int(c.get("strong", 0)) > int(c.get("visible", 0)):
            failed.append("strong > visible [%s]" % k)
        if int(c.get("strong_exposed", 0)) > int(c.get("strong", 0)):
            failed.append("strong_exposed > strong [%s]" % k)
    ts = sorted(float(t) for t in thresholds)
    gt = bw.get("gt") or {}
    for a, b_ in zip(ts, ts[1:]):
        if int(gt.get("%g" % b_, 0)) > int(gt.get("%g" % a, 0)):
            failed.append("阈值单调性破坏：N(d>%g) > N(d>%g)" % (b_, a))
    if brows and int(bw.get("rows_n")) is not None and int(bw.get("rows_n")) != len(brows):
        failed.append("rows_n %s != 明细行数 %d" % (bw.get("rows_n"), len(brows)))
    return dict(ok=not failed, failed=failed,
                checks=["visible+hidden+undetermined=total", "strong_exposed<=strong<=visible",
                        "threshold_monotone", "rows_n==brows"])


def _area_sample_depth(points, target_tris):
    """Measure only original samples strictly away from the shell boundary."""
    from tools.gate.g1gate import _shell_boundary_band

    vertices = target_tris.reshape(-1, 3)
    indices = np.arange(len(vertices)).reshape(-1, 3)
    dists = si_geom.closest_dists(points, vertices, indices)[0]
    # S3 chooses a deterministic side for boundary ties. Do not measure shifted points
    # or trust any point inside the radius of that displacement.
    clearance = max(4.0 * _shell_boundary_band(vertices), 1e-12)
    away = dists > clearance
    accepted = dists[away]
    if len(accepted):
        inside = np.abs(si_geom.winding_numbers(points[away], vertices, indices)) > 0.5
        accepted = accepted[inside]
    best = float(accepted.max() * 1000.0) if len(accepted) else None
    return dict(status="sampled_lower_bound" if best is not None else "no_strict_inside_samples",
                s3_inside_samples=len(points), strict_inside_samples=len(accepted),
                sampled_lower_bound_mm=best, excluded_near_boundary=int((~away).sum()))


def _shells_with_bad_depth_evidence(si, tri_part):
    """Do not infer depth into a shell with known self-crossing or degenerate faces."""
    distrust = set()
    for item in si.get("evidence") or ():
        a = tri_part[item["face_a"]]
        b = item.get("face_b")
        if item.get("type") == "DEGENERATE_GEOMETRY" or (
                b is not None and tri_part[b] == a and item.get("type") != "CONTACT"):
            distrust.add(a)
    return distrust


def _buried_sheet_crosscheck(pk, faces, rows, vrows, inside_mode, candidates_complete,
                             *, fallback=False, unsafe_shells=()):
    """Compare positive S3 area evidence to depth observations for the same directed part pair."""
    from tools.gate.g1gate import _mesh_parts, buried_sheet_rows

    has_candidate = set()
    sampled_max = {}
    indexed = False

    def index_depth_observations():
        nonlocal indexed
        if indexed:
            return
        indexed = True
        inside_key = "inside_w" if inside_mode == "winding" else "inside_p"
        for row in rows:
            a, b = row["part_a"], row["part_b"]
            has_candidate.update(((a, b), (b, a)))
        for point in vrows:
            if not point[inside_key] or point["dist_mm"] <= 0:
                continue
            row = rows[point["pair"]]
            source = row["part_a"] if point["side"] == "a" else row["part_b"]
            key = (source, point["part_other"])
            sampled_max[key] = max(sampled_max.get(key, 0.0), point["dist_mm"])

    fallback_rows = {}
    attempts = 0

    def sample_missing(source, target, points, triangles):
        nonlocal attempts
        index_depth_observations()
        key = (source, target)
        if key in sampled_max:
            return
        if not candidates_complete:
            result = dict(status="candidate_evidence_incomplete")
        elif target in unsafe_shells:
            result = dict(status="target_shell_evidence_untrusted")
        elif attempts >= AREA_DEPTH_MAX_PAIRS:
            result = dict(status="budget_exhausted")
        else:
            attempts += 1
            try:
                result = _area_sample_depth(points, triangles)
            except (ValueError, IndexError, FloatingPointError) as exc:
                result = dict(status="measurement_error", error_type=type(exc).__name__)
        result.setdefault("sampled_lower_bound_mm", None)
        fallback_rows[key] = result

    checks = []
    areas = buried_sheet_rows(_mesh_parts(pk, [[v + 1 for v in f] for f in faces]), checks,
                              on_positive=sample_missing if fallback else None)
    if areas:
        index_depth_observations()
    pairs = []
    for fraction, source, target, _, position in areas:
        key = (source, target)
        depth = sampled_max.get(key)
        status = ("sampled_positive" if depth is not None else
                  "no_positive_sample" if key in has_candidate else "no_candidates")
        pairs.append(dict(source_part=source, target_shell=target, area_fraction=fraction,
                          position=position, depth_status=status, sampled_max_mm=depth))
        if key in fallback_rows:
            pairs[-1]["area_depth_fallback"] = fallback_rows[key]
    area_unverified = any(row.get("exec") == "UNVERIFIED" for row in checks)
    missing = sum(row["sampled_max_mm"] is None for row in pairs)
    return dict(scope="s3_buried_sheet_warnings", pairs=pairs, unmeasured_pairs=missing,
                area_exec="UNVERIFIED" if area_unverified else "OK",
                exec="UNVERIFIED" if missing or area_unverified or not candidates_complete else "OK")


def analyze(obj, *, outdir=None, line_mm=DEFAULT_LINE_MM, thresholds=DEFAULT_THRESHOLDS,
            samples="vertices", inside_mode="winding", include_same=False, audit=False,
            si_json=None, max_pairs=None, write=True, progress=None,
            candidate_mode="all_cross", classify_visible=False, vis_dirs=64,
            boundary_near_mm=20.0, check_buried_sheets=False, buried_sheet_depth_fallback=False):
    from tools.geometry import self_intersect as SI
    from tools.part import part_peek

    if samples not in ("vertices", "full"):
        raise ValueError("samples 只认 vertices / full")
    if inside_mode not in ("winding", "parity"):
        raise ValueError("inside_mode 只认 winding / parity")
    if candidate_mode not in ("old_gt_line", "all_cross"):
        raise ValueError("candidate_mode 只认 old_gt_line / all_cross")
    if si_json:
        si = read_json(si_json)
    else:
        si = SI.check_file(str(obj), max_candidates=None, max_report=10 ** 9)
    source_sha16 = _sha16(obj)
    evidence_sha16 = si.get("src_sha16")
    if evidence_sha16 and evidence_sha16 != source_sha16:
        raise ValueError("自交证据 src_sha16 与输入 OBJ 不符；请用当前 OBJ 重跑")
    V, faces, tris, t2p = si_geom.load_obj_tris(obj)
    health = si_geom.mesh_health(V, tris)
    if health["nonfinite_vertices"] or health["nonfinite_tris"]:
        raise SystemExit("selfint_true_depth: 网格含 NaN/Inf（顶点 %d、三角 %d），拒绝给出结论"
                         % (health["nonfinite_vertices"], health["nonfinite_tris"]))
    if len(tris) != int(si.get("triangles", -1)):
        raise SystemExit("selfint_true_depth: 三角数对不上（%d vs %s）——三角化顺序变了，先修口径"
                         % (len(tris), si.get("triangles")))
    pk = part_peek.analyze(str(obj), vertex_maps=True, with_bowtie=False)
    vc = np.asarray(pk["vertex_comp"], dtype=np.int64)
    tri_part = si_geom.tri_part_ids(tris, vc, n_verts=len(V))
    diag_mm = float(si.get("diag", 0.0)) * 1000.0

    pairs, cmeta = collect_candidates(si, tri_part, line_mm, include_same, candidate_mode)
    n_before_cap = len(pairs)
    truncated = bool(max_pairs and n_before_cap > int(max_pairs))
    if max_pairs:
        pairs = pairs[:int(max_pairs)]
    incomplete = list(cmeta["incomplete_reasons"])
    if truncated:
        incomplete.append("max_pairs")
    if si_json and not evidence_sha16:
        incomplete.append("source_unverified")
    if si_json and ("evidence_truncated" not in si or
                    (len(tris) >= 2 and "candidate_overflow" not in si)):
        incomplete.append("upstream_coverage_unknown")
    complete = not incomplete
    cand_gen = dict(mode=candidate_mode, filter_declared=cmeta["filter_declared"],
                    filter_rule=cmeta["filter_rule"],
                    evidence_total=cmeta["evidence_total"],
                    candidates_before_filter=cmeta["candidates_before_filter"],
                    candidates_eligible=cmeta["candidates_eligible"],
                    candidates_after_filter=cmeta["candidates_after_filter"],
                    same_part_excluded=cmeta["same_part_excluded"],
                    missing_face_or_depth=cmeta["missing_face_or_depth"],
                    truncated=truncated, incomplete_reasons=incomplete,
                    complete=complete, formal_statistics_eligible=complete)
    if not complete:
        import sys as _sys
        _sys.stderr.write("selfint_true_depth: 警告：候选证据不能用于正式统计（%s），"
                          "仅供诊断对照\n" % "、".join(incomplete))
    if not pairs:
        rows, vrows = [], []
    else:
        rows, vrows = measure_pairs(V, tris, tri_part, pairs, samples=samples,
                                    inside_mode=inside_mode, progress=progress)

    def _vals(key):
        return [r[key] for r in rows]

    summ = dict(
        tool=TOOL, rev=REV, obj=str(obj), src_sha16=source_sha16,
        line_mm=float(line_mm), thresholds=[float(t) for t in thresholds],
        samples=samples, inside_mode=inside_mode, include_same=bool(include_same),
        candidate_mode=candidate_mode, old_below_line=cmeta["old_below_line"],
        candidate_generation=cand_gen,
        geometry_health=si_geom.mesh_health(V, tris),
        shell_audit=shell_audit(tris, tri_part),
        diag_mm=round(diag_mm, 3), pairs=len(rows),
        old_mm=_counts([r["old_depth_mm"] for r in rows], thresholds),
        true_w_mm=_counts(_vals("true_depth_w_mm"), thresholds),
        true_p_mm=_counts(_vals("true_depth_p_mm"), thresholds),
        true_n_mm=_counts(_vals("true_depth_n_mm"), thresholds),
        true_w_zero=int(sum(1 for r in rows if r["true_depth_w_mm"] == 0.0)),
        true_w_max_mm=round(max(_vals("true_depth_w_mm")), 3) if rows else 0.0,
        true_p_max_mm=round(max(_vals("true_depth_p_mm")), 3) if rows else 0.0,
        parity_vs_winding_diff=int(sum(1 for r in rows
                                       if abs(r["true_depth_w_mm"] - r["true_depth_p_mm"]) > 0.05)),
        buried_w=buried_vertices(vrows, thresholds, "inside_w", vpart=vc),
        buried_p=buried_vertices(vrows, thresholds, "inside_p", vpart=vc),
        note="true_depth = 采样点到对方件壳面最近距离的最大值（在对方壳内才计）；旧零值不代表无穿透；mm=模型单位×1000；"
             "pair 计数有扇出：一个深埋顶点会连到对方多个三角，缺陷数以 buried_w（去重顶点）为准",
    )
    sampled_max = summ["true_w_max_mm" if inside_mode == "winding" else "true_p_max_mm"]
    summ["depth_measurement"] = dict(
        scope="candidate_samples_only", inside_mode=inside_mode,
        status=("sampled_positive" if sampled_max > 0 else
                "no_positive_sample" if rows else "no_candidates"),
        sampled_max_mm=sampled_max if sampled_max > 0 else None)
    if check_buried_sheets or buried_sheet_depth_fallback:
        unsafe = _shells_with_bad_depth_evidence(si, tri_part) if buried_sheet_depth_fallback and complete else ()
        summ["buried_sheet_crosscheck"] = _buried_sheet_crosscheck(
            pk, faces, rows, vrows, inside_mode, complete,
            fallback=buried_sheet_depth_fallback, unsafe_shells=unsafe)
    if audit:
        summ["audit_winding"] = audit_winding(vrows, thresholds)

    brows = buried_table(vrows, V, vc, "inside_w") if (write and outdir) else []
    if classify_visible:
        brows = annotate_buried_visibility(brows, V, tris, tri_part, dirs_n=vis_dirs,
                                           min_dist=min(thresholds),
                                           boundary_near_mm=boundary_near_mm)
        if brows:
            cls = {("%g" % t): dict(total=0, visible=0, hidden=0, undetermined=0,
                                   strong=0, near_boundary=0, opening_excluded=0,
                                   strong_exposed=0) for t in thresholds}
            for r in brows:
                frac = float(r.get("vis_frac") or 0.0)
                bd = r.get("boundary_mm")
                near = bd is not None and float(bd) <= float(boundary_near_mm)
                for t in thresholds:
                    if float(r["dist_mm"]) > float(t):
                        c = cls["%g" % t]
                        c["total"] += 1
                        if r.get("visible") is None:
                            # 没标注/标注失败不默认成隐藏，单列为无法判定并留在分母里
                            c["undetermined"] += 1
                            continue
                        c["visible" if r["visible"] else "hidden"] += 1
                        if frac >= 0.15:
                            c["strong"] += 1
                            if not near:
                                c["strong_exposed"] += 1
                        if r["visible"] and near:
                            c["near_boundary"] += 1
                            c["opening_excluded"] += 1
            summ["buried_w"]["visibility_gt"] = cls
            summ["buried_w"]["visibility_cfg"] = dict(dirs=int(vis_dirs), strong_frac=0.15,
                                                      boundary_near_mm=float(boundary_near_mm))
            summ["buried_w"]["rows_n"] = len(brows)
            inv = check_invariants(summ, brows, thresholds)
            summ["invariants"] = inv
            if not inv["ok"]:
                raise SystemExit("selfint_true_depth: 统计不变量失败，拒绝出报告：%s" % inv["failed"])
    if write and outdir:
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "true_depth_pairs.csv"), "w", encoding="utf-8", newline="") as f:
            cols = ["pair", "part_a", "part_b", "face_a", "face_b", "old_depth_mm",
                    "pen_depth_mm", "out_depth_mm", "true_depth_mm", "true_depth_w_mm",
                    "true_depth_p_mm", "true_depth_n_mm", "n_inside_w", "n_inside_p",
                    "n_samples", "px_mm", "py_mm", "pz_mm"]
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in rows:
                w.writerow(r)
        with open(os.path.join(outdir, "true_depth_vertices.csv"), "w", encoding="utf-8", newline="") as f:
            cols = ["pair", "side", "tag", "vertex", "part_other", "dist_mm",
                    "winding", "inside_w", "inside_p", "inside_n"]
            w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
            w.writeheader()
            for r in vrows:
                w.writerow(r)
        write_json(os.path.join(outdir, "true_depth_summary.json"), summ, indent=2)
        with open(os.path.join(outdir, "buried_vertices.csv"), "w", encoding="utf-8", newline="") as f:
            cols = ["vertex", "source_part", "target_shell", "dist_mm", "winding",
                    "inside_p", "inside_n", "x_mm", "y_mm", "z_mm"]
            if classify_visible:
                cols += ["visible", "visibility_status", "vis_frac", "vis_dirs",
                         "sampling_directions", "boundary_mm", "boundary_ambiguous",
                         "opening_excluded", "convergence_status",
                         "n_faces", "n_visible_faces"]
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for r in brows:
                w.writerow(r)
        summ["buried_w"]["rows_csv"] = "buried_vertices.csv"
        summ["buried_w"]["rows_n"] = len(brows)
    return dict(summary=summ, rows=rows, vertex_rows=vrows)


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    pos, kv = parse_kv_argv(argv)
    if not pos:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/mesh/mesh_selfint_true_depth.py <x.obj> --outdir OUT "
              "[--line-mm 5] [--thresholds 5,13] [--samples vertices|full] [--audit] "
              "[--candidates old_gt_line|all_cross] [--check-buried-sheets] [--buried-sheet-depth-fallback]")
        return 2
    obj = pos[0]
    if not os.path.exists(obj):
        print("selfint_true_depth: 找不到 %s" % obj)
        return 2
    outdir = kv.get("outdir") or os.path.join(os.path.dirname(os.path.abspath(obj)), "selfint_true_depth")
    thr = [float(x) for x in kv.get("thresholds", "5,13").replace("，", ",").split(",") if x.strip()]
    r = analyze(obj, outdir=outdir,
                line_mm=float(kv.get("line_mm", DEFAULT_LINE_MM)),
                thresholds=thr,
                samples=kv.get("samples", "vertices"),
                inside_mode=kv.get("inside", "winding"),
                candidate_mode=kv.get("candidates", "all_cross"),
                classify_visible="classify_visible" in kv,
                vis_dirs=int(kv.get("vis_dirs", 64)),
                boundary_near_mm=float(kv.get("boundary_near_mm", 20.0)),
                include_same="include_same" in kv,
                audit="audit" in kv,
                check_buried_sheets="check_buried_sheets" in kv,
                buried_sheet_depth_fallback="buried_sheet_depth_fallback" in kv,
                si_json=kv.get("si_json"),
                max_pairs=int(kv["max_pairs"]) if kv.get("max_pairs") else None,
                progress=lambda a, b: print("  … %d/%d 对" % (a, b), flush=True))
    s = r["summary"]
    tag = "旧>%.1f mm" % s["line_mm"] if s["candidate_mode"] == "old_gt_line" else "all_cross"
    print("TRUE-DEPTH %s：候选跨件对(%s) %d 对（旧口径≤线 %d 对，对角线 %.0f mm）"
          % (os.path.basename(obj), tag, s["pairs"], s["old_below_line"], s["diag_mm"]))
    sa = s.get("shell_audit") or {}
    if not sa.get("all_watertight", True):
        print("  ⚠ 非水密壳 %d 个（绕数/奇偶仅近似）：%s"
              % (len(sa.get("nonwatertight") or {}),
                 ", ".join("件%s(边%d)" % (k, v["boundary_edges"])
                           for k, v in (sa.get("nonwatertight") or {}).items())[:160]))
    print("  旧口径 >阈值 mm：%s" % s["old_mm"])

    def sampled_label(value):
        return "%.2f mm（仅采样）" % value if value > 0 else "未量到正深度"

    if not s["pairs"]:
        print("  真深度未测：无严格相交候选，不代表 0 mm 或无埋入")
    else:
        print("  真深度 绕数>阈值 mm：%s（零值 %d 对，最大读数 %s）"
              % (s["true_w_mm"], s["true_w_zero"], sampled_label(s["true_w_max_mm"])))
        print("  真深度 奇偶口径：%s（最大读数 %s，与绕数不一致 %d 对）"
              % (s["true_p_mm"], sampled_label(s["true_p_max_mm"]), s["parity_vs_winding_diff"]))
    area = s.get("buried_sheet_crosscheck")
    if area is not None:
        print("  S3 埋入交叉检查：%s，面积超线 %d 对，其中 %d 对没有正深度读数"
              % (area["exec"], len(area["pairs"]), area["unmeasured_pairs"]))
        for pair in area["pairs"]:
            extra = pair.get("area_depth_fallback")
            if extra and extra["sampled_lower_bound_mm"] is not None:
                print("    件 #%d → 壳 #%d 补采下界 %.3f mm（%d 个严格体内点；不改变验收）"
                      % (pair["source_part"], pair["target_shell"], extra["sampled_lower_bound_mm"],
                         extra["strict_inside_samples"]))
    bw = s.get("buried_w") or {}
    if bw and s["pairs"]:
        print("  去重埋入顶点（顶点×目标壳，pair 扇出已消除）：>阈值 %s（最大读数 %s，涉及目标壳 %s）"
              % (bw["gt"], sampled_label(bw["max_mm"]),
                 ",".join("%s:%d" % (k, v) for k, v in list(bw["by_target_shell"].items())[:8])))
        bst = bw.get("by_source_target") or {}
        if bst:
            print("  埋入来源（源件->目标壳: >最小阈值个数）%s"
                  % ",".join("%s:%d" % (k, v) for k, v in list(bst.items())[:8]))
        vg = bw.get("visibility_gt")
        if vg:
            cfg = bw.get("visibility_cfg") or {}
            print("  外露分层（%d 向，强外露≥0.15，近边界≤%g mm）：%s"
                  % (int(cfg.get("dirs", 64)), float(cfg.get("boundary_near_mm", 20.0)),
                     "；".join("%s mm 可见%d/隐藏%d/强%d(其中离边界远%d)/近边界%d"
                              % (k, v["visible"], v["hidden"], v.get("strong", 0),
                                 v.get("strong_exposed", 0), v.get("near_boundary", 0))
                              for k, v in vg.items())))
    if "audit_winding" in s:
        for k, v in s["audit_winding"].items():
            print("  阈值敏感性 %s：%s max %.2f" % (k, v["gt"], v["max_mm"]))
    print("  → %s" % outdir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())