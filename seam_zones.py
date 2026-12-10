# -*- coding: utf-8 -*-
"""seam_zones.py — 把缝按头部语义分区记账：眼周 / 眉骨 / 鼻 / 嘴 / 发际 / 耳侧 / 头顶 / 后脑 / 面部其余

为什么需要它：`uv_seam_metrics` 只说「251mm 露在正面」，说不出这 251mm 压在眼上还是压在
发际线上——两者处置完全不同（前者必须避让，后者就是一条分缝）。

做法：
  1. 先按比例（下巴→头顶归一）在头壳上放 8 个锚点：眼周 L/R、眉骨、鼻、嘴、发际、耳侧 L/R。
     皮肤是画上去的（head 只有 3 个连通块：主壳 8292 面 + 两片挂在 ±380mm 的发饰），
     没有独立的眼/唇几何，所以锚点只能按人像比例估，这一点在输出里要写明。
  2. 锚点做多源 Dijkstra（测地距离），每个顶点归最近的那个锚点；超出 0.22H 的再按
     「后脑 / 头顶 / 下颌」三条几何规则兜底。
  3. 缝边按两端顶点归属记账；只有两侧面都可见的缝记进「可见」一列（口径同 uv_seam_metrics）。

  python3 _rigcheck/seam_zones.py head.obj [--json out.json] [--png out.png]
"""
import argparse
import collections
import heapq
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import uv_seam_metrics as M

ZONES = ["眼周L", "眼周R", "眉骨", "鼻", "嘴", "发际", "耳侧L", "耳侧R",
         "头顶", "后脑", "面部其余", "下颌/颈"]


def _main_component(P, F):
    """head 里挂着两片发饰（±380mm），分区只在主壳上做"""
    par = list(range(len(P)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for f in F:
        for a, b in ((f[0], f[1]), (f[1], f[2])):
            ra, rb = find(int(a)), find(int(b))
            if ra != rb:
                par[rb] = ra
    cnt = collections.Counter(find(i) for i in range(len(P)))
    main = max(cnt, key=cnt.get)
    keep = np.array([find(int(f[0])) == main for f in F])
    return F[keep], np.unique(F[keep]), int(keep.sum()), len(F)


def label_vertices(P, F, mv, eye=0.46, brow=0.55, hair=0.74):
    ys, xs, zs = P[:, 1], P[:, 0], P[:, 2]
    chin, top = ys[mv].min(), ys[mv].max()
    H = top - chin
    W = xs[mv].max() - xs[mv].min()
    inmv = np.zeros(len(P), bool)
    inmv[mv] = True

    def anchor(x, y, rad):
        m = (np.abs(xs - x) < rad) & (np.abs(ys - y) < rad) & inmv
        if not m.any():
            m = (np.abs(ys - y) < rad * 1.6) & inmv
        i = np.flatnonzero(m)
        return int(i[np.argmax(zs[i])])

    seeds = {
        "眼周L": [anchor(-0.19 * W, chin + eye * H, 0.10 * H)],
        "眼周R": [anchor(0.19 * W, chin + eye * H, 0.10 * H)],
        "眉骨": [anchor(-0.19 * W, chin + brow * H, 0.07 * H),
                 anchor(0.19 * W, chin + brow * H, 0.07 * H)],
        "鼻": [anchor(0.0, chin + 0.36 * H, 0.06 * H)],
        "嘴": [anchor(0.0, chin + 0.26 * H, 0.06 * H)],
        "发际": [anchor(0.0, chin + hair * H, 0.09 * H)],
        "耳侧L": [anchor(-0.48 * W, chin + 0.42 * H, 0.08 * H)],
        "耳侧R": [anchor(0.48 * W, chin + 0.42 * H, 0.08 * H)],
    }
    adj = [[] for _ in range(len(P))]
    for f in F:
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            a, b = int(a), int(b)
            w = float(np.linalg.norm(P[a] - P[b]))
            adj[a].append((b, w))
            adj[b].append((a, w))
    dist = np.full(len(P), np.inf)
    lab = np.full(len(P), -1, int)
    pq = []
    names = list(seeds)
    for k, vs in seeds.items():
        for vi in vs:
            dist[vi] = 0.0
            lab[vi] = names.index(k)
            heapq.heappush(pq, (0.0, vi))
    while pq:
        d, u = heapq.heappop(pq)
        if d > dist[u]:
            continue
        for v, w in adj[u]:
            nd = d + w
            if nd < dist[v] - 1e-9:
                dist[v] = nd
                lab[v] = lab[u]
                heapq.heappush(pq, (nd, v))
    names = names + ["头顶", "后脑", "面部其余", "下颌/颈"]
    zmin = zs[mv].min()
    zthr = zmin + 0.25 * (zs[mv].max() - zmin)
    for i in mv:
        if lab[i] >= 0 and dist[i] <= 0.22 * H:
            continue
        if ys[i] < chin + 0.14 * H:
            lab[i] = names.index("下颌/颈")
        elif zs[i] < zthr:
            lab[i] = names.index("后脑")
        elif ys[i] > chin + 0.85 * H:
            lab[i] = names.index("头顶")
        else:
            lab[i] = names.index("面部其余")
    return lab, dict(chin=float(chin), H=float(H), W=float(W), seeds=seeds)


def report(path, eye=0.46, brow=0.55, hair=0.74):
    V, F, UV, UVp = M.load_obj(path)
    s = 1000.0 if np.abs(V).max() < 10 else 1.0
    res, _root, _d, mk = M.measure(V * s, F, UVp, UV, return_masks=True)
    P, F, E, seam, vis = mk["P"], mk["F"], mk["E"], mk["seam"], mk["vis"]
    Fmain, mv, nkeep, nall = _main_component(P, F)
    lab, geo = label_vertices(P, Fmain, mv, eye, brow, hair)

    # e2f 必须用未裁剪的 F 建：vis 是按 F 的原始面序排的，用主壳局部序号会错位
    e2f = {}
    for fi, f in enumerate(F):
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            e2f.setdefault((min(int(a), int(b)), max(int(a), int(b))), []).append(fi)

    out = {z: {"all": 0.0, "vis": 0.0} for z in ZONES}
    for ei in np.flatnonzero(seam):
        a, b = int(E[ei, 0]), int(E[ei, 1])
        L = float(np.linalg.norm(P[a] - P[b]))
        k = lab[a] if lab[a] >= 0 else lab[b]
        if k < 0:
            continue
        out[ZONES[k]]["all"] += L
        fs = e2f.get((min(a, b), max(a, b)), [])
        if len(fs) == 2 and vis[fs[0]] and vis[fs[1]]:
            out[ZONES[k]]["vis"] += L
    tot = sum(v["all"] for v in out.values()) or 1.0
    totv = sum(v["vis"] for v in out.values()) or 1.0
    rows = [{ "zone": z, "all_mm": round(v["all"], 1), "all_pct": round(v["all"] / tot * 100, 1),
              "vis_mm": round(v["vis"], 1), "vis_pct": round(v["vis"] / totv * 100, 1)}
            for z, v in out.items()]
    rows.sort(key=lambda r: -r["all_mm"])
    return {"obj": os.path.basename(path), "charts": res["charts"],
            "seam_mm": res["seam_len_mm"], "vis_mm": res["seam_vis_mm"],
            "main_faces": nkeep, "unit_faces": nall,
            "geo": {"H_mm": round(geo["H"], 1), "W_mm": round(geo["W"], 1)},
            "zones": rows,
            "note": "眼/嘴/鼻无独立几何（皮肤为贴图），锚点按人像比例估算"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("obj")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    rep = report(a.obj)
    print("SEAMZONES %s｜%d 片｜缝 %.0fmm，可见 %.0fmm｜主壳 %d/%d 面"
          % (rep["obj"], rep["charts"], rep["seam_mm"], rep["vis_mm"],
             rep["main_faces"], rep["unit_faces"]))
    print("%-10s %10s %8s %10s %8s" % ("分区", "全缝mm", "占比", "可见mm", "可见占比"))
    for r in rep["zones"]:
        if r["all_mm"] <= 0.5:
            continue
        print("%-10s %10.1f %7.1f%% %10.1f %7.1f%%"
              % (r["zone"], r["all_mm"], r["all_pct"], r["vis_mm"], r["vis_pct"]))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
