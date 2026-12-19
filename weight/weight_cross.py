# -*- coding: utf-8 -*-
"""weight_cross.py — 指骨串权重探针：数、改、验三件事一起出（默认只读）

    blender -b x.blend -P _rigcheck/weight_cross.py -- [--part arm_R] [--side R] \
        [--margin 0.003] [--apply] [--save x.fixed.blend] [--json r.json]

判据（几何，不看统计）：每个顶点取其家族内主导骨；若「最近指骨」不是它、且
距离优势 > margin（默认 3mm），记为串。**同链相邻节**（f6.03 输给 f6.02 这类）单独计数，
属分带重叠的正常项，不进判红。

为什么不能靠统计（ADR-009 §二十.90）：Tripo 权重已归一，串指是「方向错」不是「量错」，
有权率/权重和/影响骨数/purity 在缺陷点与正常点上读数一致 —— 统计工具在这里天然失明。
姿态也大半失明（弯指 40° 位移变化 p50 = 0.00mm），真正看得见的是几何判据与跨边台阶。

处置（--apply）：把串出去的那部分权重按 `--frac`（默认 0.5）搬给最近指骨，再对受影响
顶点做一轮一环平滑并逐点归一；`--save` 另存副本，原文件不动。
"""
import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))


def is_finger(name, side="R"):
    """`DEF-f3.02.R` / `DEF-thumb.01.R` 是真指骨；`DEF-forearm.R` 不算。"""
    if not name.endswith("." + side):
        return False
    stem = name.split(".")[0]
    if stem == "DEF-thumb":
        return True
    return stem.startswith("DEF-f") and stem[5:6].isdigit()


def same_chain(a, b):
    """同一条指链（只差一节号）→ 分带重叠，不算串。"""
    return a.split(".")[0] == b.split(".")[0]


def classify(dom, near, d_own, d_near, margin=0.003):
    """ok / same（同链邻节）/ cross（跨链抢权重）/ none（无主导骨）。"""
    if dom is None or near is None:
        return "none"
    if dom == near:
        return "ok"
    if same_chain(dom, near):
        return "same"
    return "cross" if (d_own - d_near) > margin else "ok"


def judgeable(name, suffixes=(".02", ".03")):
    """只判指中以后的段；`.01`（指基）与掌缘退出判定（几何代理在那儿不可靠）。"""
    if name is None:
        return False
    for suf in suffixes:
        if ("." + suf.strip(".") + ".") in name:
            return True
    return False


def geo_dijkstra(n_vert, edges, seeds, coords):
    """多源 Dijkstra（返回每个顶点到最近种子的测地距离；不可达 = inf）。"""
    import heapq
    nb = [[] for _ in range(n_vert)]
    for a, b in edges:
        d = float(np.linalg.norm(coords[a] - coords[b]))
        nb[a].append((b, d))
        nb[b].append((a, d))
    dist = np.full(n_vert, np.inf)
    h = []
    for s in seeds:
        dist[s] = 0.0
        h.append((0.0, s))
    heapq.heapify(h)
    while h:
        d, u = heapq.heappop(h)
        if d > dist[u] + 1e-12:
            continue
        for v, w in nb[u]:
            nd = d + w
            if nd < dist[v] - 1e-12:
                dist[v] = nd
                heapq.heappush(h, (nd, v))
    return dist


from infrastructure.registry import limits as LIM  # noqa: E402  判据外置：界在 criteria/weight_cross.json
from proc_io import write_json  # noqa: E402

_STEP_P95_MAX = LIM.param("weight_cross", "step_p95_max")   # 界外置（2026-12-12），默认值不再写死在签名里
_FAM_W_MIN = LIM.param("weight_cross", "fam_w_min")


def verdict(n_cross, step_p95=None, step_p95_max=None):
    """跨链串点 0 且台阶 p95 不超线 → PASS；有串点 → FAIL。"""
    step_p95_max = _STEP_P95_MAX if step_p95_max is None else step_p95_max
    if not n_cross and (step_p95 is None or step_p95 <= step_p95_max):
        return "PASS"
    return "FAIL"


def _co(m):
    from pose import pose_sweep as ps
    return ps._co(m).astype(float)


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    from core.geom import seg_dist as _seg_dist

    part = str(o.get("part", ""))
    side = str(o.get("side", "R"))
    margin = float(o.get("margin", 0.003))
    frac = float(o.get("frac", 0.5))
    smooth = int(o.get("smooth-rings", 1))
    judge_segs = tuple(x.strip() for x in str(o.get("judge-segs", ".02,.03")).split(",") if x.strip())
    nearest_by = str(o.get("nearest", "geo"))          # geo（测地，默认）| euclid
    method = str(o.get("method", "geo-soft"))          # geo-soft（按覆盖面积软分配）| transfer
    sigma_mm = float(o.get("sigma-mm", 8.0))
    region_mm = float(o.get("region-mm", 0.0))     # 归属区半径上限（0=不限）；超出的掌面/袖面不算指区
    if not part:
        from hand import hand_finger_count as fc
        part = fc.pick_part("DEF-hand." + side, "arm_" + side)
    m = bpy.data.objects.get(part)
    if m is None:
        print("WEIGHT_CROSS SKIP 没有件 " + part)
        return 2
    arm = next((x for x in bpy.data.objects if x.type == "ARMATURE"
                and ("DEF-hand." + side) in x.data.bones), None)
    if arm is None:
        print("WEIGHT_CROSS SKIP 没有手骨")
        return 2

    fam = [b for b in arm.data.bones if b.name.endswith("." + side)
           and (is_finger(b.name, side) or b.name == "DEF-hand." + side)]
    fingers = [b.name for b in fam if is_finger(b.name, side)]
    if not fingers:
        print("WEIGHT_CROSS SKIP 家族内没有指骨")
        return 2
    gname = {m.vertex_groups[b.name].index: b.name for b in fam if b.name in m.vertex_groups}
    seg = {b.name: (np.array(b.head_local, float), np.array(b.tail_local, float)) for b in fam}
    V = _co(m)
    dmat = np.stack([_seg_dist(V, *seg[f]) for f in fingers], axis=1)
    # 种子＝当前被该指骨主导的顶点（骨在面上的覆盖区），这才是「覆盖面积」的口径
    seed_of = {}
    for v in m.data.vertices:
        g, best = None, -1.0
        for gg in v.groups:
            if gg.group in gname and gg.weight > best:
                g, best = gg.group, gg.weight
        if g is None:
            continue
        bn = gname[g]
        if bn in fingers:
            seed_of.setdefault(bn, []).append(v.index)
    if nearest_by == "geo":
        geo = {f: geo_dijkstra(len(m.data.vertices), [(e.vertices[0], e.vertices[1])
                                                    for e in m.data.edges],
                               seed_of.get(f, []), V) for f in fingers}
        gmat = np.stack([geo[f] for f in fingers], axis=1)
        near_i = np.argmin(gmat, axis=1)
        duse = np.where(np.isfinite(gmat), gmat, 9.9)
    else:
        gmat = dmat
        near_i = np.argmin(dmat, axis=1)
        duse = dmat

    def w_of(i):
        return {gname[g.group]: g.weight for g in m.data.vertices[i].groups if g.group in gname}

    dom = {}
    for i in range(len(m.data.vertices)):
        w = w_of(i)
        dom[i] = max(w, key=w.get) if w else None

    rows = {"ok": [], "same": [], "cross": [], "none": [], "palm": [], "other": []}
    for i, bn in dom.items():
        ni = int(near_i[i])
        if bn == "DEF-hand." + side:          # 掌区归手骨是正常的，不算串指
            rows["palm"].append((i, bn, ni))
            continue
        if bn not in fingers:
            rows["other"].append((i, bn, ni))
            continue
        if not judgeable(bn, judge_segs):
            rows["same" if bn != fingers[ni] else "ok"].append((i, bn, ni))
            continue
        kind = classify(bn, fingers[ni], duse[i, fingers.index(bn)] if bn in fingers else 9.9,
                        duse[i, ni], margin)
        rows[kind].append((i, bn, ni))
    cross = rows["cross"]

    cover = {}
    for k, f in enumerate(fingers):
        reg = [i for i in range(len(m.data.vertices))
               if np.isfinite(gmat[i, k]) and near_i[i] == k and dom.get(i) is not None
               and (region_mm <= 0 or gmat[i, k] <= region_mm / 1000.0)]
        if not reg:
            continue
        own = 0
        lost = {}
        for i in reg:
            bn = dom.get(i)
            if bn is not None and bn.split(".")[0] == f.split(".")[0]:
                own += 1
            else:
                lost[bn or "-"] = lost.get(bn or "-", 0) + 1
        cover[f] = {"region": len(reg), "own": own,
                    "cover": round(own / float(len(reg)), 3),
                    "lost_to": {k2: v2 for k2, v2 in sorted(lost.items(), key=lambda x: -x[1])[:2]}}

    def step_p95():
        """跨边同名骨权重差 = 折叠风险代理（系数越平滑越小）。"""
        vals = [w_of(i) for i in range(len(m.data.vertices))]
        per = []
        for e in m.data.edges:
            a, b = vals[e.vertices[0]], vals[e.vertices[1]]
            d = [abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in (set(a) | set(b))]
            per.append(max(d) if d else 0.0)
        return float(np.percentile(per, 95)), float(np.percentile(per, 99))

    step0 = step_p95()
    idx = [r[0] for r in cross]

    def pose_shift():
        """逐指末端弯 40°，量受影响点相对静止位的位移（mm）。"""
        out = {}
        if not idx:
            return out
        for bn in [f for f in fingers if f.endswith(".03." + side)]:
            for b in arm.pose.bones:
                b.rotation_mode = "XYZ"
                b.rotation_euler = (0, 0, 0)
            pb = arm.pose.bones.get(bn)
            if pb is None:
                continue
            pb.rotation_euler = (0, math.radians(40), 0)
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            me = m.evaluated_get(dg).to_mesh()
            P = np.array([m.matrix_world @ v.co for v in me.vertices], float)
            m.evaluated_get(dg).to_mesh_clear()
            out[bn] = np.linalg.norm(P - V, axis=1)[idx]
            pb.rotation_euler = (0, 0, 0)
        bpy.context.view_layer.update()
        return out

    p0 = pose_shift()
    res = {"part": part, "side": side, "margin_mm": margin * 1000.0,
           "judge_segs": list(judge_segs), "nearest": nearest_by,
           "n_cross": len(cross), "n_same_chain": len(rows["same"]),
           "n_ok": len(rows["ok"]), "n_no_dom": len(rows["none"]),
           "n_palm": len(rows["palm"]), "n_other": len(rows["other"]),
           "coverage": cover,
           "pairs": sorted({"%s->%s" % (r[1], fingers[r[2]]) for r in cross}),
           "step_p95_before": round(step0[0], 4), "step_p99_before": round(step0[1], 4),
           "pose_before_mm": {k: round(float(np.median(v)), 2) for k, v in p0.items()},
           "verdict_before": verdict(len(cross), step0[0])}

    if o.get("apply") and method == "cover":
        # 目标：测地归属到某指的中/远节、但本链权重 < cover-min 的点 → 按 exp(-(d/sigma)^2) 补
        cover_min = float(o.get("cover-min", 0.80))
        targets = []
        for k, f in enumerate(fingers):
            if not judgeable(f, judge_segs):
                continue
            for i in range(len(m.data.vertices)):
                if not np.isfinite(gmat[i, k]) or near_i[i] != k:
                    continue
                if region_mm > 0 and gmat[i, k] > region_mm / 1000.0:
                    continue
                fam_w = sum(w_of(i).get(x, 0.0) for x in fingers)
                bn = dom.get(i)
                if bn is not None and bn.split(".")[0] == f.split(".")[0]:
                    continue               # 已归本链，覆盖到位
                if fam_w < _FAM_W_MIN:      # 家族权重太薄（袖口/旁件）不归指区管（界见 criteria）
                    continue
                if True:
                    targets.append(i)
        targets = sorted(set(targets))
        moved = []
        for i in targets:
            fam_w = sum(w_of(i).get(x, 0.0) for x in fingers)
            ds = gmat[i]
            ds = np.where(np.isfinite(ds), ds, 9.9)
            sc = np.exp(-((ds / (sigma_mm / 1000.0)) ** 2))
            if sc.sum() <= 1e-9:
                continue
            props = sc / sc.sum() * fam_w
            for k2, f2 in enumerate(fingers):
                m.vertex_groups[f2].add([i], float(props[k2]), "REPLACE")
            moved.append(fam_w)
        res["n_targets"] = len(targets)
        idx = list(targets)                    # 姿态复核换成这批点

    if o.get("apply"):
        moved = res.get("moved_weight", 0.0)
        res["moved_weight"] = moved
        for i, bn, ni in (cross if method != "cover" else []):
            fam_w = sum(w_of(i).get(f, 0.0) for f in fingers)
            if method == "geo-soft":
                # 软分配：按 exp(-(d/sigma)^2) 摊到各指骨，己骨距离大就自然让位；总量守恒
                ds = gmat[i]
                if not np.all(np.isfinite(ds)):
                    ds = np.where(np.isfinite(ds), ds, 9.9)
                sc = np.exp(-((ds / (sigma_mm / 1000.0)) ** 2))
                if sc.sum() <= 1e-9:
                    continue
                props = sc / sc.sum() * fam_w
                for k, f in enumerate(fingers):
                    m.vertex_groups[f].add([i], float(props[k]), "REPLACE")
                    moved.append(float(fam_w * (1.0 - sc[fingers.index(bn)] / sc.sum())))
            else:
                wv = w_of(i).get(bn, 0.0)
                m.vertex_groups[bn].add([i], wv * (1.0 - frac), "REPLACE")
                m.vertex_groups[fingers[ni]].add([i], wv * frac, "ADD")
                moved.append(wv * frac)
        # 一环平滑：只在受影响点+1 环上做一次，逐点按家族权重和归一
        nb = {}
        for e in m.data.edges:
            a, b = e.vertices
            nb.setdefault(a, set()).add(b)
            nb.setdefault(b, set()).add(a)
        ring = set(idx)
        for r in range(smooth):
            nxt = set(ring)
            for i in ring:
                nxt |= nb.get(i, set())
            ring = nxt
        for i in ring:
            base = w_of(i)
            acc = {k: v for k, v in base.items()}
            n = 1
            for j in nb.get(i, set()):
                for k, v in w_of(j).items():
                    acc[k] = acc.get(k, 0.0) + v
                n += 1
            tot = sum(acc.values())
            if tot <= 1e-6:
                continue
            for k, v in acc.items():
                if k in m.vertex_groups:
                    m.vertex_groups[k].add([i], v / tot, "REPLACE")
        if method != "cover":
            res["moved_weight"] = round(float(sum(moved)), 3)
        res["method"] = method
        res["moved_p50"] = round(float(np.median(moved)), 3) if moved else 0.0
        res["frac"] = frac
        res["smooth_rings"] = smooth
        # 复核
        seed2 = {}
        for v in m.data.vertices:
            g, best = None, -1.0
            for gg in v.groups:
                if gg.group in gname and gg.weight > best:
                    g, best = gg.group, gg.weight
            if g is not None and gname[g] in fingers:
                seed2.setdefault(gname[g], []).append(v.index)
        V2 = _co(m)
        if nearest_by == "geo":
            geo2 = {f: geo_dijkstra(len(m.data.vertices), [(e.vertices[0], e.vertices[1])
                                                         for e in m.data.edges],
                                    seed2.get(f, []), V2) for f in fingers}
            gmat2 = np.stack([geo2[f] for f in fingers], axis=1)
        else:
            gmat2 = np.stack([_seg_dist(V2, *seg[f]) for f in fingers], axis=1)
        gmat2 = np.where(np.isfinite(gmat2), gmat2, 9.9)
        near2 = np.argmin(gmat2, axis=1)
        dom2 = {}
        for i in range(len(m.data.vertices)):
            w = w_of(i)
            dom2[i] = max(w, key=w.get) if w else None
        left = 0
        for i, bn in dom2.items():
            if bn is None or bn not in fingers:
                continue
            ni = int(near2[i])
            if classify(bn, fingers[ni], gmat2[i, fingers.index(bn)], gmat2[i, ni], margin) == "cross":
                left += 1
        step1 = step_p95()
        if method == "cover":
            p0 = pose_shift()                  # idx 变了，基准重算
        p1 = pose_shift()
        res["n_cross_after"] = left
        res["step_p95_after"] = round(step1[0], 4)
        res["pose_after_mm"] = {k: round(float(np.median(v)), 2) for k, v in p1.items()}
        res["pose_shift_mm"] = {k: round(float(np.median(np.abs(p1[k] - p0[k]))), 2)
                                for k in p1 if k in p0}
        res["verdict_after"] = verdict(left, step1[0])
        sp = str(o.get("save", ""))
        if sp:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(sp))
            res["saved"] = os.path.abspath(sp)

    cov_vals = [v["cover"] for v in cover.values()]
    print("WEIGHT_CROSS 覆盖 min %.2f / p50 %.2f（%d 根指骨）" % (
        min(cov_vals) if cov_vals else 0.0, float(np.median(cov_vals)) if cov_vals else 0.0,
        len(cov_vals)))
    print("WEIGHT_CROSS %s｜跨链串 %d 点／同链邻节 %d 点｜台阶 p95 %.3f→%s｜%s%s" % (
        part, res["n_cross"], res["n_same_chain"], res["step_p95_before"],
        res.get("step_p95_after", "-"), res["verdict_after"] if o.get("apply") else res["verdict_before"],
        ("｜" + json.dumps(res["pairs"], ensure_ascii=False)) if res["pairs"] else ""))
    jp = o.get("json")
    if jp:
        write_json(jp, res, indent=1)
        print("WEIGHT_CROSS json -> " + jp)
    return 0 if (res.get("verdict_after") or res["verdict_before"]) == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main() or 0)
