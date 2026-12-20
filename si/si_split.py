# -*- coding: utf-8 -*-
"""si_split.py — 自交按「同件自卷 / 跨件层叠」拆开，并按法向深度分档（只读，纯 Python）

## 为什么需要这一件

`g1gate` 的 `SELF_INTERSECT` 是**单一 0 容忍**判据：只要 `intersection_pairs > 0` 就 `BLOCKED`。
2026-12-15 实测四版特莉波卡白模（同一生成线、同一风格诉求）**4/4 全部 BLOCKED**：

    v1 7,724 / v2 6,731 / v3 7,358 / v4 8,301 处真穿模

一个把整条生成线 100% 判死的门禁不具区分力——这与本仓 2026-12-09 记过的
「非流形一手遮天」（判据非对称 → 几乎件件可中）是同一种病：**判据没分层，数字就不分派责任**。

本工具不加判据、不改 `g1gate` 的判定，只把同一批穿模拆成两列：

  · `same`  —— 同一连通件内部自卷（责任：回生成端 / 改模）
  · `cross` —— 两个不同件之间穿插（责任：衣层贴合，本地做 clearance / push-out）

再按**法向深度**（`depth_rel` = 深度 / 包围盒对角线）分档，回答「这么多处里有多少是真的穿出去」：

    v3：8,191 对里深度 >1% 对角线（≈13 mm）的只有 106 对，p50 深度 0.108%（≈1.4 mm）

## 口径与陷阱

1. **面号对齐**：`self_intersect` 把多边形扇形三角化后编号；本工具按同一个 `_tri_fan` 顺序
   重建 `三角 → 多边形` 映射，再经 `part_peek.analyze(vertex_maps=True)` 的 `vertex_comp`
   取面所属连通件。多边形含洞（三角化顺序变化）时会偏一件，故输出里带 `mismatch` 自检：
   面数与 `tri2poly` 长度对不上直接报错，不静默。
2. **跨件 ≠ 缺陷**：衣层压在身体上、荷叶边压裙面，在 AI 一次性生成里是常态；是否可接受
   取决于 `--min-depth-rel` 这条线，**这条线归人定**（ADR-013/014 的先例：阈值不批准就留 null）。
   默认 1% 只是"先给个能比的尺"，不是验收门。
3. **件间判定用的是连通件，不是语义件**：Tripo 白模的 85 件是连通的碎壳，不是"袖/裙/发"。
   所以本工具回答"是不是同一个壳自己在卷"，不回答"哪件衣服穿模了"。
4. **深度线按边长尺度定，不按固定 mm 也不按固定对角线比例**（2026-12-15 定）：
   `depth_lines` 默认扫 0.5×/1×/2× **中位边长**。三条线对应三种处置：
   - `< 0.5×边` —— 小于顶点间距，网格分辨率表达不了，只能靠法线偏置/材质或整体 push-out；
   - `0.5×–1×` —— 半条边到一条边，逐点 clearance 可修，记读数不判死；
   - `> 1×` —— 至少一整个面跑到另一侧，几何上可见，必须改几何；
   - `> 2×` —— 整片穿出，本地 clearance 修不动，回生成端或改摆桩。
   固定 2 mm 在 1.45 m 高的角色上等于 0.26 条边（全落在不可见区，判死等于全否）；
   1% 对角线在同类角色上 = 13 mm ≈ 1.7 条边，反而把真穿放过去。尺度线才随 Q 版/巨人的尺寸自动走。

5. **不改闸**：本工具退出码只表达"跑通/跑不通"，不表达 pass/fail。

## 用法

    python _rigcheck/si_split.py <x.obj> [--min-depth-rel=0.01] [--lines-mm=2,5.2,10.4]
                                 [--json out.json] [--max-candidates=0]

输出（stdout）：一版一行总览 + TOP 跨件对；`--json` 落全量。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

from paths_hash import TOOL_REPO_ROOT  # noqa: E402
import collections
import os
import sys

_HERE = str(TOOL_REPO_ROOT)
_PARTS = os.path.join(_HERE, "tools", "part")
if _PARTS not in sys.path:
    sys.path.insert(0, os.path.join(_HERE, "tools", "part"))

from proc_io import write_json
from paths_hash import sha16_file as _sha16  # noqa: E402
from core.cli import parse_probe_args as parse_kv_argv
from core.geom import edge_scale_mm as _edge_scale_mm

REV = 2
DEFAULT_MIN_DEPTH_REL = 0.01   # 「深穿」参考线；不是验收门，见口径 2
DEFAULT_SITE_RADIUS_MM = 12.0    # 位点聚簇半径（面-对事件去重成物理位置）
DEFAULT_SITE_DEEP_MM = 20.0      # 深穿位点统计线（与 g1gate SI_DEEP_MM 对齐）


def _faces_of_obj(path):
    """OBJ 面表（顶点号 1-based）。只用于把三角号折回多边形号。"""
    faces = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            if ln.startswith("f "):
                faces.append([int(t.split("/")[0]) for t in ln.split()[1:]])
    return faces


def _verts_of_obj(path):
    """OBJ 顶点表（0-based）。只用于算边长尺度，不参与穿模判定。"""
    vs = []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            if ln.startswith("v "):
                q = ln.split()
                vs.append((float(q[1]), float(q[2]), float(q[3])))
    return vs


def _tri2poly(faces):
    """与 self_intersect._tri_fan 同序：多边形 i 贡献 len-2 个三角。"""
    m = []
    for pi, f in enumerate(faces):
        m.extend([pi] * max(0, len(f) - 2))
    return m


def _event_pen_rel(e, diag_mm):
    """有符号真穿透（pen，扎入负侧）占对角线比例；旧证据缺 pen 才回落 depth。"""
    v = e.get("pen_depth_rel")
    if v is not None:
        return float(v)
    if e.get("pen_depth") is not None:
        return float(e["pen_depth"]) * 1000.0 / diag_mm if diag_mm else 0.0
    return float(e.get("depth_rel") or 0.0)


def _event_pen_mm(e, diag_mm):
    return _event_pen_rel(e, diag_mm) * diag_mm if diag_mm else 0.0


def _event_any_mm(e, diag_mm):
    """历史 max(pen,out) 口径深度（mm），仅用于 *_any 对照列。"""
    d = float(e.get("depth_rel") or 0.0) * diag_mm
    if not d and e.get("depth") is not None:
        d = float(e["depth"]) * 1000.0
    return d


def _depth_summary(ev, comp_of, diag_mm, min_depth_rel, lines_mm):
    """按 signed pen 汇总深穿计数与深度线；`*_any` 保留历史 max(pen,out) 口径对照。"""
    out = {"deep_same": 0, "deep_cross": 0,
           "deep_same_any": 0, "deep_cross_any": 0,
           "out_only_same": 0, "out_only_cross": 0,
           "depth_lines": []}
    rows = []
    for e in ev:
        same = comp_of(e["face_a"]) == comp_of(e["face_b"])
        pr = _event_pen_rel(e, diag_mm)
        any_mm = _event_any_mm(e, diag_mm)
        pen_mm = _event_pen_mm(e, diag_mm)
        if e.get("depth_rel") is not None:
            dr = float(e["depth_rel"])
        else:
            dr = any_mm / diag_mm if diag_mm else 0.0
        pen_gt = pr > min_depth_rel
        any_gt = dr > min_depth_rel
        if pen_gt:
            out["deep_same" if same else "deep_cross"] += 1
        if any_gt:
            out["deep_same_any" if same else "deep_cross_any"] += 1
            if not pen_gt:
                out["out_only_same" if same else "out_only_cross"] += 1
        rows.append((pen_mm, any_mm, same))
    for mm in lines_mm:
        out["depth_lines"].append({
            "mm": round(float(mm), 2),
            "rel_of_diag": round(float(mm) / diag_mm, 6) if diag_mm else None,
            # same/cross = 真穿透（pen）过线；*_any = 历史 max(pen,out) 过线
            "same": sum(1 for p, a, sm in rows if sm and p > mm),
            "cross": sum(1 for p, a, sm in rows if (not sm) and p > mm),
            "same_any": sum(1 for p, a, sm in rows if sm and a > mm),
            "cross_any": sum(1 for p, a, sm in rows if (not sm) and a > mm),
            "same_out_only": sum(1 for p, a, sm in rows if sm and a > mm and not p > mm),
            "cross_out_only": sum(1 for p, a, sm in rows if (not sm) and a > mm and not p > mm),
        })
    return out


def _site_clusters(ev, radius_mm=DEFAULT_SITE_RADIUS_MM, deep_mm=DEFAULT_SITE_DEEP_MM):
    """把 face-pair 事件按位置聚成物理位点（复用 si_cluster.cluster_points 唯一实现）。

    「处」是面-对事件数；同一处穿模会被多张三角面重复命中。位点=空间连通簇。
    真穿透位点只对 pen≥deep_mm 的事件单独聚类——不能借浅事件链式连接把两个深穿
    位点并成一个（单链聚类会被中间浅事件桥接，2026-12-18 常服 v1 实测 3→2）。
    """
    from si import si_cluster as SC
    pts, meta = [], []
    for e in ev:
        pos = e.get("position")
        if not pos:
            continue
        p = [float(pos[0]) * 1000.0, float(pos[1]) * 1000.0, float(pos[2]) * 1000.0]
        pen_mm = float(e["pen_depth"] if e.get("pen_depth") is not None
                       else (e.get("depth") or 0.0)) * 1000.0
        pts.append(p)
        meta.append(pen_mm)
    groups = SC.cluster_points(pts, radius_mm) if pts else []
    clusters = []
    for g in groups:
        n = len(g)
        clusters.append({
            "center_mm": [round(sum(pts[i][0] for i in g) / n, 1),
                          round(sum(pts[i][1] for i in g) / n, 1),
                          round(sum(pts[i][2] for i in g) / n, 1)],
            "n_events": n,
            "max_pen_mm": round(max(meta[i] for i in g), 2),
        })
    clusters.sort(key=lambda c: (-c["n_events"], -c["max_pen_mm"]))
    dpts = [pts[i] for i in range(len(pts)) if meta[i] >= deep_mm]
    dgroups = SC.cluster_points(dpts, radius_mm) if dpts else []
    deep_clusters = []
    for g in dgroups:
        n = len(g)
        deep_clusters.append({
            "center_mm": [round(sum(dpts[i][0] for i in g) / n, 1),
                          round(sum(dpts[i][1] for i in g) / n, 1),
                          round(sum(dpts[i][2] for i in g) / n, 1)],
            "n_events": n,
            "max_pen_mm": round(max(meta[i] for i in g), 2),
        })
    deep_clusters.sort(key=lambda c: (-c["n_events"], -c["max_pen_mm"]))
    return {"radius_mm": radius_mm, "deep_mm": deep_mm,
            "count": len(clusters), "deep_pen_count": len(deep_clusters),
            "clusters": clusters,
            "deep_clusters": deep_clusters,
            "deep_centers_mm": [c["center_mm"] for c in deep_clusters]}


def split(path, min_depth_rel=DEFAULT_MIN_DEPTH_REL, eps_rel=None, max_candidates=0, lines_mm=None):
    from core import self_intersect as SI
    import part_peek

    kw = {"max_candidates": None if not max_candidates else max_candidates, "max_report": 10 ** 9}
    if eps_rel is not None:
        kw["eps_rel"] = float(eps_rel)
    si = SI.check_file(path, **kw)

    pk = part_peek.analyze(path, vertex_maps=True)
    vc, parts = pk["vertex_comp"], pk["parts"]
    faces = _faces_of_obj(path)
    t2p = _tri2poly(faces)
    if len(t2p) != si["triangles"]:
        raise SystemExit("si_split: 三角数对不上（%d vs %d）——多边形三角化顺序变了，先修口径再跑"
                         % (len(t2p), si["triangles"]))

    def comp_of(tri):
        pi = t2p[tri]
        cs = [vc[v - 1] for v in faces[pi] if 0 <= v - 1 < len(vc)]
        return collections.Counter(cs).most_common(1)[0][0] if cs else -1

    diag_mm = si.get("diag", 0) * 1000
    ev = [e for e in (si.get("evidence") or []) if e.get("face_b") is not None]
    same = cross = 0
    pair_hits = collections.Counter()
    pair_dep = collections.defaultdict(list)
    depths = []
    for e in ev:
        a, b = comp_of(e["face_a"]), comp_of(e["face_b"])
        dr = float(e.get("depth_rel") or 0.0)
        depths.append(dr)
        k = tuple(sorted((a, b)))
        pair_hits[k] += 1
        pair_dep[k].append(dr)
        if a == b:
            same += 1
        else:
            cross += 1

    top = []
    for (a, b), n in pair_hits.most_common(10):
        ds = sorted(pair_dep[(a, b)])
        top.append({
            "a": a, "b": b,
            "a_faces": parts[a]["faces"] if 0 <= a < len(parts) else None,
            "b_faces": parts[b]["faces"] if 0 <= b < len(parts) else None,
            "a_y": parts[a]["y_band"] if 0 <= a < len(parts) else None,
            "b_y": parts[b]["y_band"] if 0 <= b < len(parts) else None,
            "hits": n, "depth_rel_p50": ds[len(ds) // 2],
        })
    depths.sort()
    med_mm, mean_mm = _edge_scale_mm(_verts_of_obj(path), faces)
    # 深度线：默认取 0.5×/1×/2× 中位边长。理由见 docstring「尺度线」一节——
    # 固定 mm 不随资产缩放走，1% 对角线在大头身角色上又偏宽（本资产 1% = 1.7 条边 = 13 mm）。
    if lines_mm is None:
        lines_mm = []
        if med_mm:
            lines_mm = [0.5 * med_mm, med_mm, 2.0 * med_mm]
    lines_mm = [float(x) for x in (lines_mm or [])]
    summ = _depth_summary(ev, comp_of, diag_mm, min_depth_rel, lines_mm)
    deep_same, deep_cross = summ["deep_same"], summ["deep_cross"]
    depth_lines = summ["depth_lines"]
    sites = _site_clusters(ev)
    pct = lambda q: depths[min(len(depths) - 1, int(q * len(depths)))] if depths else 0.0
    return {
        "file": path, "tool": "si_split", "rev": REV,
        "src_sha16": _sha16(path),
        "triangles": si["triangles"], "parts": len(parts),
        "pairs": si["intersection_pairs"], "unique": si["unique_intersections"],
        "same": same, "cross": cross,
        # REV=2：deep_* 改为 signed pen 口径（真扎入）；*_any 保留历史 max(pen,out) 对照
        "deep_same": deep_same, "deep_cross": deep_cross,
        "deep_same_any": summ["deep_same_any"], "deep_cross_any": summ["deep_cross_any"],
        "out_only_same": summ["out_only_same"], "out_only_cross": summ["out_only_cross"],
        "deep_basis": "pen_depth",
        "min_depth_rel": min_depth_rel,
        "depth_rel_p50": pct(0.5), "depth_rel_p90": pct(0.9),
        "depth_rel_rel_max": depths[-1] if depths else 0.0,
        "diag_mm": diag_mm,
        "median_edge_mm": round(med_mm, 2) if med_mm else None,
        "mean_edge_mm": round(mean_mm, 2) if mean_mm else None,
        "depth_lines": depth_lines,
        # 给下游（g1_pick / variant_select）一个稳定字段名：1× 中位边长这条线才是「几何上可见」的界。
        "same_gt1edge": (depth_lines[1]["same"] if len(depth_lines) == 3 else None) if lines_mm else None,
        "cross_gt1edge": (depth_lines[1]["cross"] if len(depth_lines) == 3 else None) if lines_mm else None,
        "sites": sites,
        "top_pairs": top,
        "note": ("same=同件自卷（回生成端/改模）；cross=跨件层叠（本地 clearance）；"
                 "deep_* 与 depth_lines 的 same/cross 为有符号 pen_depth 口径，*_any 为历史 max(pen,out) 对照；"
                 "sites 是面-对事件按 12mm 空间聚类后的物理位点；min_depth_rel 是参考线不是门"),
    }


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio     # 同目录模块，缺了就不该跑
    ensure_utf8_stdio()
    pos, kv = parse_kv_argv(argv)
    if not pos:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/si_split.py <x.obj> [--min-depth-rel=0.01] [--json out.json]")
        return 2
    path = pos[0]
    if not os.path.exists(path):
        print("si_split: 找不到 %s" % path)
        return 2
    lines = kv.get("lines_mm")
    lines = [float(x) for x in lines.replace("，", ",").split(",") if x.strip()] if lines else None
    r = split(path,
              min_depth_rel=float(kv.get("min_depth_rel", DEFAULT_MIN_DEPTH_REL)),
              eps_rel=kv.get("eps_rel"),
              max_candidates=int(kv.get("max_candidates", 0) or 0),
              lines_mm=lines)
    tot = (r["same"] + r["cross"]) or 1     # 分母用「去重对」，不是 si 的 pairs（两者口径不同）
    print("SI-SPLIT %s：%d 对去重穿模（si 计 %d 处）= 同件自卷 %d（%.0f%%）+ 跨件层叠 %d（%.0f%%）"
          % (os.path.basename(path), tot, r["pairs"], r["same"], 100.0 * r["same"] / tot,
             r["cross"], 100.0 * r["cross"] / tot))
    print("        真穿透(pen) >%.1f%% 对角线：同件 %d / 跨件 %d；历史 max(pen,out) 口径：同件 %d / 跨件 %d"
          % (100 * r["min_depth_rel"], r["deep_same"], r["deep_cross"],
             r["deep_same_any"], r["deep_cross_any"]))
    print("        深度 >%.1f%% 对角线的：p50 %.3f%%、p90 %.3f%%、max %.3f%%（对角线 %.0f mm）；"
          "物理位点 %d（真穿透位点 %d，%gmm 聚类）"
          % (100 * r["min_depth_rel"], 100 * r["depth_rel_p50"], 100 * r["depth_rel_p90"],
             100 * r["depth_rel_rel_max"], r["diag_mm"],
             r["sites"]["count"], r["sites"]["deep_pen_count"], r["sites"]["radius_mm"]))
    if r.get("median_edge_mm"):
        print("        边长尺度：中位 %.2f mm / 平均 %.2f mm（深度线默认 0.5×/1×/2× 中位边长）"
              % (r["median_edge_mm"], r["mean_edge_mm"]))
        for L in r["depth_lines"]:
            print("          线 %6.2f mm（对角 %.4f%%）：同件 %d / 跨件 %d"
                  % (L["mm"], 100 * (L["rel_of_diag"] or 0), L["same"], L["cross"]))
    print("        件数 %d；TOP 对（y=件重心归一高度）：" % r["parts"])
    for t in r["top_pairs"][:6]:
        print("          #%s(%s面,y=%.2f) × #%s(%s面,y=%.2f)：%d 处，depth p50 %.3f%%"
              % (t["a"], t["a_faces"], t["a_y"] or 0, t["b"], t["b_faces"], t["b_y"] or 0,
                 t["hits"], 100 * t["depth_rel_p50"]))
    if kv.get("json"):
        out = os.path.abspath(kv["json"])
        write_json(out, r, indent=1)
        print("        → %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())