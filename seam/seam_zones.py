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
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import exit_cli  # noqa: E402
import argparse
import collections
import heapq
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

from uv import uv_seam_metrics as M
ZONES = ["眼周L", "眼周R", "眉骨", "鼻", "嘴", "发际", "耳侧L", "耳侧R",
         "头顶", "后脑", "面部其余", "下颌/颈"]

# 四肢/躯干没有「器官」，用「长轴三段 × 前后」这种通用带形分区：
# 膝前、肘前这种位置就是真正会糊的地方，所以前后必须分开。
BAND_ZONES = ["近端前", "近端后", "中段前", "中段后", "远端前", "远端后"]

# 躯干按服装结构切：领口 / 胸 / 腹 / 髋摆 / 下缘，除领口外都分前后。
# 分界不按等高，是按这件「连衣裙」的实测轮廓定的：y 轴 480(下缘)~1030(领口)，
# 收腰在 865~920、肩线在 960 左右，所以 0.87/0.62/0.45/0.20 这几刀正好落在结构缝上。
BODY_ZONES = ["领口", "胸前", "胸后", "腹前", "腹后", "髋前", "髋后", "下缘前", "下缘后"]


def _main_component(P, F):
    """head 里挂着两片发饰（±380mm），分区只在主壳上做。

    面共享顶点连通（`f0-f1`、`f1-f2` 两条边即串起整面）。主壳取最大；**并列时按顶点下标
    升序第一支**——与旧实现「Counter 按根插入顺序、max 取首个」对齐，避免并列壳翻面。
    """
    from core.topo import components
    F = np.asarray(F)
    edges = []
    for f in F:
        edges.append((int(f[0]), int(f[1])))
        edges.append((int(f[1]), int(f[2])))
    labels, sizes = components(len(P), edges)
    sizes = np.asarray(sizes)
    top = int(sizes.max())
    cand = np.flatnonzero(sizes == top)
    first = None
    for i in range(len(P)):                     # 找「第一个出现的最大壳」
        if labels[i] in cand:
            first = int(labels[i]); break
    keep = np.array([bool(first is not None and labels[int(f[0])] == first) for f in F])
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


def label_bands(P, F, mv):
    """长轴三等分 × 前(+Z)/后 六带；近端 = 长轴坐标最大的一端（腿=髋侧、臂=肩侧）"""
    p = P[mv]
    span = p.max(0) - p.min(0)
    ax = int(np.argmax(span))
    lo, hi = p[:, ax].min(), p[:, ax].max()
    other = np.delete(np.arange(3), ax)
    lab = np.full(len(P), -1, int)
    t = (P[mv, ax] - lo) / max(hi - lo, 1e-9)
    band = np.where(t < 1 / 3.0, 2, np.where(t < 2 / 3.0, 1, 0))   # 0=近 1=中 2=远
    # 前后必须按「本段自己的 z 中位」分：腿是弯的，用全身中位会把小腿判反
    zmed = float(np.median(p[:, 2]))
    for b in (0, 1, 2):
        m = band == b
        if m.sum() > 4:
            zmed_b = float(np.median(P[mv][m, 2]))
        else:
            zmed_b = zmed
        lab[mv[m]] = b * 2 + (P[mv][m, 2] <= zmed_b).astype(int)
    return lab, dict(axis="xyz"[ax], extent_mm=float(span[ax]),
                     span_mm=[round(float(v), 1) for v in span],
                     z_median=round(zmed, 1))


def label_body(P, F, mv):
    """躯干五段（领口/胸/腹/髋摆/下缘）× 前后；领口整段不分前后（它是绕颈一圈）"""
    ys = P[:, 1]
    lo, hi = ys[mv].min(), ys[mv].max()
    t = (ys - lo) / max(hi - lo, 1e-9)
    lab = np.full(len(P), -1, int)
    edges = [0.20, 0.45, 0.62, 0.87]          # 下缘 | 髋 | 腹 | 胸 | 领口
    band = np.digitize(t, edges)               # 0..4
    zmed = float(np.median(P[mv, 2]))
    for b, (front, back) in zip(range(5), [(7, 8), (5, 6), (3, 4), (1, 2), (0, 0)]):
        m = mv[band[mv] == b]
        if not len(m):
            continue
        if b == 4:
            lab[m] = 0
            continue
        zmed_b = float(np.median(P[m, 2])) if len(m) > 4 else zmed
        lab[m[np.flatnonzero(P[m, 2] > zmed_b)]] = front
        lab[m[np.flatnonzero(P[m, 2] <= zmed_b)]] = back
    return lab, dict(axis="y", height_mm=float(hi - lo),
                     edges=[round(e, 2) for e in edges],
                     z_median=round(zmed, 1))


def profiles(eye=0.46, brow=0.55, hair=0.74):
    """档案注册表：新增一档只在这里挂一行（分区名表 + 打标函数 + 说明）"""
    return {
        "head": {"zones": ZONES, "note": "眼/嘴/鼻无独立几何（皮肤为贴图），锚点按人像比例估算",
                 "label": lambda P, F, mv: label_vertices(P, F, mv, eye, brow, hair)},
        "limb": {"zones": BAND_ZONES, "note": "长轴三段×前后六带；近端=长轴坐标最大端",
                 "label": label_bands},
        "body": {"zones": BODY_ZONES, "note": "领口/胸/腹/髋摆/下缘五段×前后；领口整段不分前后",
                 "label": label_body},
    }


def zone_labels(P, Fmain, mv, profile, eye=0.46, brow=0.55, hair=0.74):
    """统一入口：返回 (顶点标签, 几何摘要, 分区名表, 说明)"""
    spec = profiles(eye, brow, hair)[profile]
    lab, geo = spec["label"](P, Fmain, mv)
    return lab, geo, spec["zones"], spec["note"]


def zone_stats(P, F, E, seam, vis, lab, znames):
    """缝/面积按分区记账（纯函数，head/limb/body 共用）：返回行表 + 合计"""
    e2f = {}
    for fi, f in enumerate(F):                      # 必须用未裁剪的 F：vis 按原始面序排
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            e2f.setdefault((min(int(a), int(b)), max(int(a), int(b))), []).append(fi)

    acc = {z: {"all": 0.0, "vis": 0.0, "area": 0.0} for z in znames}
    for ei in np.flatnonzero(seam):
        a, b = int(E[ei, 0]), int(E[ei, 1])
        L = float(np.linalg.norm(P[a] - P[b]))
        k = lab[a] if lab[a] >= 0 else lab[b]
        if k < 0:
            continue
        acc[znames[k]]["all"] += L
        fs = e2f.get((min(a, b), max(a, b)), [])
        if len(fs) == 2 and vis[fs[0]] and vis[fs[1]]:
            acc[znames[k]]["vis"] += L

    A3 = M.face_areas3(P, F)                        # 面积只算可见面
    for fi in np.flatnonzero(vis):
        ks = [lab[int(v)] for v in F[fi] if lab[int(v)] >= 0]
        if ks:
            acc[znames[max(set(ks), key=ks.count)]]["area"] += float(A3[fi])

    tot = sum(v["all"] for v in acc.values()) or 1.0
    totv = sum(v["vis"] for v in acc.values()) or 1.0
    tota = sum(v["area"] for v in acc.values()) or 1.0
    rows = [{"zone": z, "all_mm": round(v["all"], 1), "all_pct": round(v["all"] / tot * 100, 1),
             "vis_mm": round(v["vis"], 1), "vis_pct": round(v["vis"] / totv * 100, 1),
             "vis_area_pct": round(v["area"] / tota * 100, 1),
             "enrich": round((v["vis"] / totv) / (v["area"] / tota + 1e-9), 2)}
            for z, v in acc.items()]
    rows.sort(key=lambda r: -r["all_mm"])
    return rows, {"seam_mm": tot, "vis_mm": totv, "area_mm2": tota}


def report(path, eye=0.46, brow=0.55, hair=0.74, profile="head"):
    V, F, UV, UVp = M.load_obj(path)
    s = 1000.0 if np.abs(V).max() < 10 else 1.0
    res, _root, _d, mk = M.measure(V * s, F, UVp, UV, return_masks=True)
    P, F, E, seam, vis = mk["P"], mk["F"], mk["E"], mk["seam"], mk["vis"]
    Fmain, mv, nkeep, nall = _main_component(P, F)
    lab, geo, znames, note = zone_labels(P, Fmain, mv, profile, eye, brow, hair)
    rows, _tot = zone_stats(P, F, E, seam, vis, lab, znames)
    return {"obj": os.path.basename(path), "profile": profile, "charts": res["charts"],
            "seam_mm": res["seam_len_mm"], "vis_mm": res["seam_vis_mm"],
            "main_faces": nkeep, "unit_faces": nall,
            "geo": ({k: (round(v, 1) if isinstance(v, float) else v) for k, v in geo.items()
                     if k != "seeds"}),
            "zones": rows, "note": note}


def render_png(path, out, profile="head"):
    """正面正交投影：面按分区染色，缝画黑线（只画主壳）"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    V, F, UV, UVp = M.load_obj(path)
    s = 1000.0 if np.abs(V).max() < 10 else 1.0
    res, _r, _d, mk = M.measure(V * s, F, UVp, UV, return_masks=True)
    P, F, E, seam = mk["P"], mk["F"], mk["E"], mk["seam"]
    Fmain, mv, _nk, _na = _main_component(P, F)
    lab, _g, znames, _n = zone_labels(P, Fmain, mv, profile)
    cols = ["#d62728", "#ff7f0e", "#bcbd22", "#9467bd", "#e377c2", "#1f77b4",
            "#17becf", "#7f7f7f", "#2ca02c", "#8c564b", "#f4b6b8", "#bdbdbd"]
    fig, ax = plt.subplots(figsize=(6.4, 6.4))
    for k, n in enumerate(znames):
        m = mv[lab[mv] == k]
        if len(m):
            ax.scatter(P[m, 0], P[m, 1], s=1.6, c=cols[k % len(cols)], label=n, linewidths=0)
    ax.add_collection(LineCollection([P[E[ei], :2] for ei in np.flatnonzero(seam)],
                                     colors=[(0, 0, 0, 0.6)], linewidths=0.5))
    p = P[mv][:, :2]
    lo, hi = p.min(0) - 6, p.max(0) + 6
    ax.set_xlim(lo[0], hi[0]); ax.set_ylim(lo[1], hi[1])
    ax.set_aspect("equal"); ax.axis("off")
    ax.set_title("%s｜%d 片，缝 %.0fmm，可见 %.0fmm"
                 % (os.path.basename(path), res["charts"], res["seam_len_mm"], res["seam_vis_mm"]),
                 fontsize=9)
    ax.legend(markerscale=7, fontsize=7, loc="upper center", bbox_to_anchor=(0.5, -0.01),
              frameon=False, ncol=4)
    fig.tight_layout()
    fig.savefig(out, dpi=130, bbox_inches="tight")
    plt.close(fig)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("obj")
    ap.add_argument("--profile", choices=("head", "limb", "body"), default="head")
    ap.add_argument("--png", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    rep = report(a.obj, profile=a.profile)
    if a.png:
        render_png(a.obj, a.png, a.profile)
    print("SEAMZONES %s｜%s｜%d 片｜缝 %.0fmm，可见 %.0fmm｜主壳 %d/%d 面"
          % (rep["obj"], rep["profile"], rep["charts"], rep["seam_mm"], rep["vis_mm"],
             rep["main_faces"], rep["unit_faces"]))
    print("%-10s %9s %7s %9s %7s %8s %7s"
          % ("分区", "全缝mm", "占比", "可见mm", "可见%", "可见面积%", "浓缩"))
    for r in rep["zones"]:
        if r["all_mm"] <= 0.5:
            continue
        print("%-10s %9.1f %6.1f%% %9.1f %6.1f%% %7.1f%% %7.2f"
              % (r["zone"], r["all_mm"], r["all_pct"], r["vis_mm"], r["vis_pct"],
                 r["vis_area_pct"], r["enrich"]))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(exit_cli(main))
