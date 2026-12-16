# -*- coding: utf-8 -*-
"""si_cluster.py — 跨件层叠按「件对 × 高度带 × 空间连通簇」聚类（只读，不改模）

## 为什么需要这一件

`si_split` 把自交拆成「同件自卷 / 跨件层叠」，并按深度线分档，回答的是「有多少处、多深」。
但 `1,140 对 >5 mm` 这种数字**不能直接读成修模工作量**：同一处穿透会被一圈相邻三角形各命中一次，
一个 20 mm 的口子能贡献几十对。要回答的是另外两件事：

  1. 这 892 对跨件层叠，实际落在**几个空间区域**？
  2. 这些区域是**集中在几件之间**，还是散在全身？

所以本工具做三维分组：高度带 → 件对 → 空间连通簇（半径内相邻的点合并），
并始终同时给「原始 pair 数」与「去重后簇数」两个数——前者是严重度样本，后者才是工作量。

## 口径（与 ADR-016 一致，不许私改）

· 起修线 5 mm（`SI_LAYER`，见矩阵 §6.6.3）；13 mm 只记录，不做门。
· `penetration_depth` 是「顶点到对面三角形所在平面的有符号距离」，**不是 SDF 真深度**；
  稀疏大面上会低估或高估，所以本工具的分档是严重度排序，不是绝对标定。
· 簇只按**空间距离**合并，不按三角形邻接——相邻三角形本来就该并进同一簇，这正是去重的目的。
· 不改模型、不执行 push-out、不动 H1/H2/H3 结构硬裁。

## 用法

    python _rigcheck/si_cluster.py <v3.obj> [--line-mm=5] [--radius-mm=10] [--outdir DIR]
"""
import collections
import csv
import json
import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
if os.path.join(_HERE, "part") not in sys.path:
    sys.path.insert(0, os.path.join(_HERE, "part"))

REV = 1
DEFAULT_LINE_MM = 5.0
DEFAULT_RADIUS_MM = 10.0

# 高度带（y 为包围盒归一高度，1.0 = 头顶）。边界取半开区间，免得相邻带重复计数。
BANDS = (
    (0.78, 1.01, "头/发饰"),
    (0.60, 0.78, "胸/肩袖"),
    (0.45, 0.60, "腰腹/裙"),
    (0.25, 0.45, "臀腿"),
    (-0.01, 0.25, "小腿/脚"),
)


def band_of(y):
    """归一高度 → 带名。落在带外（<0 或 >1）也归到首尾带，不返回 None。"""
    for lo, hi, name in BANDS:
        if lo <= y < hi:
            return name
    return BANDS[0][2] if y >= 1.0 else BANDS[-1][2]


def _cluster_points(points, radius):
    """把点按「距离 ≤ radius」做连通分量聚簇（网格哈希 + 并查集）。

    points: [(x, y, z), ...]（单位 mm）。返回 [[idx, ...], ...]，簇内点按原序。
    用格子哈希而不是 O(n²)：n 在这里可以是几千，n² 会拖到分钟级。
    """
    n = len(points)
    if n == 0:
        return []
    # 并查集用仓里唯一实现（core/topo.UnionFind），不在这里另写一份 find/union。
    sys.path.insert(0, os.path.join(_HERE, "core"))
    from topo import UnionFind
    uf = UnionFind(n)

    cell = radius if radius > 0 else 1e-6
    grid = collections.defaultdict(list)
    for i, p in enumerate(points):
        grid[(int(math.floor(p[0] / cell)), int(math.floor(p[1] / cell)), int(math.floor(p[2] / cell)))].append(i)
    r2 = radius * radius
    for (cx, cy, cz), idxs in grid.items():
        # 邻域 27 格；只比 i<j 的一半，靠 union 的对称性覆盖其余
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    other = grid.get((cx + dx, cy + dy, cz + dz))
                    if not other:
                        continue
                    for i in idxs:
                        pi = points[i]
                        for j in other:
                            if j <= i:
                                continue
                            pj = points[j]
                            d2 = (pi[0] - pj[0]) ** 2 + (pi[1] - pj[1]) ** 2 + (pi[2] - pj[2]) ** 2
                            if d2 <= r2:
                                uf.union(i, j)
    groups = collections.defaultdict(list)
    for i in range(n):
        groups[uf.find(i)].append(i)
    return [g for _, g in sorted(groups.items(), key=lambda kv: -len(kv[1]))]


def _pct(vals, q):
    """线性插值分位（和 numpy 默认口径一致），空列表返回 None。"""
    if not vals:
        return None
    v = sorted(vals)
    if len(v) == 1:
        return v[0]
    pos = q * (len(v) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def _verdict(pair_count, cluster_count, top3_share, max_clusters_per_pair):
    """A 局部 / B 分区 / C 扩散。阈值写死在这里，改口径就改这一处并记 ADR。"""
    if cluster_count == 0:
        return "NONE", "没有 >线深的跨件层叠"
    if cluster_count <= 8 and top3_share >= 0.75 and pair_count <= 6 and max_clusters_per_pair <= 3:
        return "A", "簇数 ≤8、前三簇覆盖 ≥75%、件对 ≤6、单件对簇数 ≤3 → 局部 clearance 候选"
    if cluster_count <= 25 and max_clusters_per_pair <= 8:
        return "B", "簇数 ≤25 或涉及多个高度带 → 分批 clearance 候选"
    return "C", "簇数 >25 或单件对反复分离 → 回生成端评估"


def _read_obj(path):
    verts, faces = [], []
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for ln in f:
            if ln.startswith("v "):
                q = ln.split()
                verts.append((float(q[1]), float(q[2]), float(q[3])))
            elif ln.startswith("f "):
                faces.append([int(t.split("/")[0]) for t in ln.split()[1:]])
    return verts, faces


BUCKET_NAMES = ("0 簇", "1 簇", "2–4 簇", "5–11 簇", "12+ 簇")


def _bucket_of(n):
    """0 簇 = 该口径下没命中（典型：只算身体时，这壳压根不碰身体）。单列一档，
    不许并进「2–4 簇」——那会把「不碰身体」读成「碰了 2–4 处」。"""
    if n <= 0:
        return "0 簇"
    return "1 簇" if n == 1 else ("2–4 簇" if n <= 4 else ("5–11 簇" if n <= 11 else "12+ 簇"))


def aggregate_shells(clusters, parts, body):
    """按「壳」聚合，**两套口径并列**（2026-12-15 补，实测教训见下方注释）。

    1. `pairs` / `clusters` / `depth_max` —— **只数「该壳 × 身体」**的簇。
       身体是 13k 面的大壳，跟 24 个外来壳各成一对；若只看「件对 48」，
       「身体 × 24 壳」会被读成 48 个互不相干的问题，工作量被放大约 2 倍。
    2. `pairs_all` / `clusters_all` / `partners` —— **数该壳与所有件的簇**。
       这一列是排期前必须看的：只按身体口径排批，会漏掉「推开身体之后
       撞上第三个件」的情况。实测 v3 的 #18（身体口径 1 簇 44 对）外推 2 mm
       后，与头发 #11 新生成 2 对、最深 21.5 mm——**身体口径里看不见**。

    两套口径的对数都不能直接相加：全伙伴口径里一对会被两个壳各记一次。
    """
    g_body = collections.defaultdict(lambda: dict(pairs=0, clusters=0, depth_max=0.0, bands=set()))
    g_all = collections.defaultdict(lambda: dict(pairs=0, clusters=0, depth_max=0.0, bands=set(),
                                                 partners=set()))
    for c in clusters:
        a, b = c["part_ids"]
        for p, o in ((a, b), (b, a)):
            if p == body or p < 0:
                continue
            ga = g_all[p]
            ga["pairs"] += c["raw_pairs"]
            ga["clusters"] += 1
            ga["depth_max"] = max(ga["depth_max"], c["depth_max"])
            ga["bands"].add(c["band"])
            ga["partners"].add(o)
            if o == body:
                gb = g_body[p]
                gb["pairs"] += c["raw_pairs"]
                gb["clusters"] += 1
                gb["depth_max"] = max(gb["depth_max"], c["depth_max"])
                gb["bands"].add(c["band"])

    shell_rows = []
    for pid in sorted(g_all, key=lambda k: -g_all[k]["pairs"]):
        ga, gb = g_all[pid], g_body[pid]
        b = parts[pid]["bbox"] if pid < len(parts) else [0, 0, 0, 0]
        shell_rows.append(dict(
            part=pid,
            faces=parts[pid]["faces"] if pid < len(parts) else None,
            y=[round(b[2], 2), round(b[3], 2)],
            pairs=gb["pairs"], clusters=gb["clusters"],
            depth_max=round(gb["depth_max"], 2), bands=sorted(gb["bands"]),
            pairs_all=ga["pairs"], clusters_all=ga["clusters"],
            depth_max_all=round(ga["depth_max"], 2), bands_all=sorted(ga["bands"]),
            partners=sorted(ga["partners"]), partner_count=len(ga["partners"]),
        ))

    def buckets_of(key_pairs, key_clusters, key_depth):
        out = collections.OrderedDict((k, dict(shells=0, pairs=0, depth_max=0.0)) for k in BUCKET_NAMES)
        for row in shell_rows:
            k = _bucket_of(row[key_clusters])
            out[k]["shells"] += 1
            out[k]["pairs"] += row[key_pairs]
            out[k]["depth_max"] = max(out[k]["depth_max"], row[key_depth])
        return out

    return (shell_rows,
            buckets_of("pairs", "clusters", "depth_max"),
            buckets_of("pairs_all", "clusters_all", "depth_max_all"))


def _edge_scale_mm(verts, faces):
    """中位边长（mm），供簇半径默认值与报告对照。"""
    seen, L = set(), []
    for fc in faces:
        n = len(fc)
        for i in range(n):
            a, b = fc[i], fc[(i + 1) % n]
            if not (0 < a <= len(verts) and 0 < b <= len(verts)):
                continue
            k = (a, b) if a < b else (b, a)
            if k in seen:
                continue
            seen.add(k)
            pa, pb = verts[a - 1], verts[b - 1]
            L.append(math.dist(pa, pb))
    if not L:
        return None
    L.sort()
    return 1000.0 * L[len(L) // 2]


def audit(path, line_mm=DEFAULT_LINE_MM, radius_mm=DEFAULT_RADIUS_MM):
    import self_intersect as SI
    import part_peek

    si = SI.check_file(path, max_candidates=None, max_report=10 ** 9)
    pk = part_peek.analyze(path, vertex_maps=True)
    vc, parts = pk["vertex_comp"], pk["parts"]
    verts, faces = _read_obj(path)

    t2p = []
    for pi, f in enumerate(faces):
        t2p.extend([pi] * max(0, len(f) - 2))
    if len(t2p) != si["triangles"]:
        raise SystemExit("si_cluster: 三角数对不上（%d vs %d）——多边形三角化顺序变了，先修口径"
                         % (len(t2p), si["triangles"]))

    def comp_of(tri):
        pi = t2p[tri]
        cs = [vc[v - 1] for v in faces[pi] if 0 <= v - 1 < len(vc)]
        return collections.Counter(cs).most_common(1)[0][0] if cs else -1

    ys = [v[1] for v in verts]
    y0, y1 = (min(ys), max(ys)) if ys else (0.0, 1.0)
    span = (y1 - y0) or 1.0
    diag_mm = si.get("diag", 0) * 1000
    med_edge = _edge_scale_mm(verts, faces)

    unclassified = 0
    unclassified_by_type = collections.Counter()
    self_pairs = 0
    rows = []
    for e in si.get("evidence") or []:
        if e.get("face_b") is None or e.get("position") is None:
            unclassified += 1
            unclassified_by_type[str(e.get("type") or "NO_TYPE")] += 1
            continue
        dr = e.get("depth_rel")
        if dr is None:
            unclassified += 1
            unclassified_by_type["NO_DEPTH:" + str(e.get("type") or "NO_TYPE")] += 1
            continue
        depth_mm = float(dr) * diag_mm
        if depth_mm <= line_mm:
            continue
        a, b = comp_of(int(e["face_a"])), comp_of(int(e["face_b"]))
        if a < 0 or b < 0:
            unclassified += 1
            unclassified_by_type["NO_COMP"] += 1
            continue
        if a == b:
            self_pairs += 1          # 同件自卷不参与跨件聚类（另有 si_split 负责）
            continue
        pos = e["position"]
        rows.append(dict(
            a=a, b=b, key=tuple(sorted((a, b))),
            p=[1000.0 * float(pos[0]), 1000.0 * float(pos[1]), 1000.0 * float(pos[2])],
            y=((float(pos[1]) - y0) / span) if span else 0.0,
            depth_mm=depth_mm, face_a=int(e["face_a"]), face_b=int(e["face_b"]),
        ))

    # ---- 件对分组 → 空间簇 ----
    by_pair = collections.defaultdict(list)
    for r in rows:
        by_pair[r["key"]].append(r)

    clusters = []
    for key in sorted(by_pair, key=lambda k: -len(by_pair[k])):
        group = by_pair[key]
        groups = _cluster_points([r["p"] for r in group], radius_mm)
        for k, idxs in enumerate(groups):
            sub = [group[i] for i in idxs]
            depths = [r["depth_mm"] for r in sub]
            xs = [r["p"][0] for r in sub]
            zs = [r["p"][2] for r in sub]
            ybands = [r["y"] for r in sub]
            rep = sorted(sub, key=lambda r: -r["depth_mm"])[:3]
            clusters.append(dict(
                cid="P%d-%d#%d" % (key[0], key[1], k),
                part_ids=[key[0], key[1]],
                band=band_of(_pct([r["y"] for r in sub], 0.5)),
                y_min=round(min(ybands), 3), y_max=round(max(ybands), 3),
                raw_pairs=len(sub),
                depth_p50=round(_pct(depths, 0.5), 2),
                depth_p95=round(_pct(depths, 0.95), 2),
                depth_max=round(max(depths), 2),
                bbox_mm=[round(min(xs), 1), round(max(xs), 1), round(min(zs), 1), round(max(zs), 1)],
                representative_faces=[[r["face_a"], r["face_b"]] for r in rep],
                part_faces=[parts[key[0]]["faces"] if key[0] < len(parts) else None,
                            parts[key[1]]["faces"] if key[1] < len(parts) else None],
            ))

    clusters.sort(key=lambda c: -c["raw_pairs"])
    total = len(rows)
    for c in clusters:
        c["share"] = round(c["raw_pairs"] / total, 4) if total else 0.0

    band_dist = collections.OrderedDict((name, 0) for _, _, name in BANDS)
    for r in rows:
        band_dist[band_of(r["y"])] += 1
    band_clusters = collections.Counter(c["band"] for c in clusters)

    pair_rank = []
    for key in sorted(by_pair, key=lambda k: -len(by_pair[k])):
        sub = by_pair[key]
        depths = [r["depth_mm"] for r in sub]
        n_cl = sum(1 for c in clusters if tuple(c["part_ids"]) == key)
        pair_rank.append(dict(
            part_a=key[0], part_b=key[1],
            part_faces=[parts[key[0]]["faces"] if key[0] < len(parts) else None,
                        parts[key[1]]["faces"] if key[1] < len(parts) else None],
            part_y=[round(parts[key[0]]["y_band"], 3) if key[0] < len(parts) and parts[key[0]].get("y_band") else None,
                    round(parts[key[1]]["y_band"], 3) if key[1] < len(parts) and parts[key[1]].get("y_band") else None],
            raw_pairs=len(sub), clusters=n_cl,
            depth_p50=round(_pct(depths, 0.5), 2),
            depth_p95=round(_pct(depths, 0.95), 2),
            depth_max=round(max(depths), 2),
            bands=sorted({band_of(r["y"]) for r in sub}),
        ))

    # ---- 按「壳」聚合 ----
    body = max(range(len(parts)), key=lambda i: parts[i].get("faces") or 0) if parts else -1
    shell_rows, buckets, buckets_all = aggregate_shells(clusters, parts, body)
    for k in buckets:
        buckets[k]["depth_max"] = round(buckets[k]["depth_max"], 2)

    top3 = sum(c["raw_pairs"] for c in clusters[:3]) / total if total else 0.0
    max_cpp = max((p["clusters"] for p in pair_rank), default=0)
    code, why = _verdict(len(pair_rank), len(clusters), top3, max_cpp)

    return dict(
        file=path, tool="si_cluster", rev=REV,
        line_mm=line_mm, radius_mm=radius_mm, diag_mm=round(diag_mm, 1),
        median_edge_mm=round(med_edge, 2) if med_edge else None,
        raw_pairs=total, self_pairs_over_line=self_pairs, unclassified=unclassified,
        unclassified_by_type=dict(unclassified_by_type),
        part_pairs=len(pair_rank), clusters=len(clusters),
        top3_share=round(top3, 4),
        band_distribution=band_dist, band_clusters=band_clusters,
        verdict=code, verdict_reason=why,
        body_part=body, shell_rows=shell_rows, shell_buckets=buckets,
        shell_buckets_all=buckets_all,
        depth_note="penetration_depth 是顶点到对面平面的有符号距离，非 SDF 真深度；分档只表严重度",
        cluster_rows=clusters, pair_rows=pair_rank,
    )


def write_outputs(r, outdir):
    os.makedirs(outdir, exist_ok=True)
    paths = {}

    p = os.path.join(outdir, "height_band_distribution.csv")
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["band", "raw_pairs", "share", "clusters"])
        tot = r["raw_pairs"] or 1
        for name, n in r["band_distribution"].items():
            w.writerow([name, n, round(n / tot, 4), r["band_clusters"].get(name, 0)])
    paths["height_band_distribution"] = p

    p = os.path.join(outdir, "part_pair_ranking.csv")
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["rank", "part_a", "part_b", "faces_a", "faces_b", "y_a", "y_b",
                    "raw_pairs", "clusters", "depth_p50_mm", "depth_p95_mm", "depth_max_mm", "bands"])
        for i, row in enumerate(r["pair_rows"], 1):
            w.writerow([i, row["part_a"], row["part_b"], row["part_faces"][0], row["part_faces"][1],
                        row["part_y"][0], row["part_y"][1], row["raw_pairs"], row["clusters"],
                        row["depth_p50"], row["depth_p95"], row["depth_max"], "|".join(row["bands"])])
    paths["part_pair_ranking"] = p

    p = os.path.join(outdir, "shell_repair_units.csv")
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["part", "faces", "y0", "y1", "bands", "partner_count", "partners",
                    "clusters_all", "pairs_all", "depth_max_all_mm",
                    "clusters_body", "pairs_body", "depth_max_body_mm"])
        for row in r.get("shell_rows") or []:
            w.writerow([row["part"], row.get("faces"), row["y"][0], row["y"][1],
                        "|".join(row.get("bands_all") or row["bands"]),
                        row.get("partner_count"), "|".join("#%d" % x for x in (row.get("partners") or [])),
                        row.get("clusters_all"), row.get("pairs_all"), row.get("depth_max_all"),
                        row["clusters"], row["pairs"], row["depth_max"]])
    paths["shell_repair_units"] = p

    p = os.path.join(outdir, "spatial_clusters.csv")
    with open(p, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cluster_id", "part_a", "part_b", "faces_a", "faces_b", "band",
                    "y_min", "y_max", "raw_pairs", "share",
                    "depth_p50_mm", "depth_p95_mm", "depth_max_mm", "bbox_x0_mm", "bbox_x1_mm", "bbox_z0_mm", "bbox_z1_mm"])
        for c in r["cluster_rows"]:
            w.writerow([c["cid"], c["part_ids"][0], c["part_ids"][1], c["part_faces"][0], c["part_faces"][1],
                        c["band"], c["y_min"], c["y_max"], c["raw_pairs"], c["share"],
                        c["depth_p50"], c["depth_p95"], c["depth_max"],
                        c["bbox_mm"][0], c["bbox_mm"][1], c["bbox_mm"][2], c["bbox_mm"][3]])
    paths["spatial_clusters"] = p

    p = os.path.join(outdir, "cluster_evidence.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    paths["cluster_evidence"] = p
    return paths


def render_report(r):
    tot = r["raw_pairs"] or 1
    lines = []
    lines.append("# 跨件层叠聚类审计 — %s" % os.path.basename(r["file"]))
    lines.append("")
    lines.append("口径：起修线 **%.1f mm**（SI_LAYER）、簇半径 **%.1f mm**、中位边长 %.2f mm、对角线 %.0f mm。%s"
                 % (r["line_mm"], r["radius_mm"], r["median_edge_mm"] or 0, r["diag_mm"], r["depth_note"]))
    lines.append("")
    lines.append("原始对 **%d** → 件对 **%d** → 空间簇 **%d**（同件自卷 >线 %d 对不计入；未归类 %d：%s）。"
                 % (tot, r["part_pairs"], r["clusters"], r["self_pairs_over_line"], r["unclassified"],
                    "、".join("%s %d" % (k, v) for k, v in sorted(r.get("unclassified_by_type", {}).items())) or "无"))
    lines.append("")
    lines.append("## 高度带分布")
    lines.append("")
    lines.append("| 高度带 | 原始对 | 占比 | 簇数 |")
    lines.append("|---|---|---|---|")
    for name, n in r["band_distribution"].items():
        lines.append("| %s | %d | %.1f%% | %d |" % (name, n, 100.0 * n / tot, r["band_clusters"].get(name, 0)))
    lines.append("")
    lines.append("## 件对排名（前 10）")
    lines.append("")
    lines.append("| # | 件对 | 面数 | y | 原始对 | 簇数 | p50 | p95 | max |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for i, row in enumerate(r["pair_rows"][:10], 1):
        lines.append("| %d | #%d×#%d | %s/%s | %s/%s | %d | %d | %.2f | %.2f | %.2f |" % (
            i, row["part_a"], row["part_b"], row["part_faces"][0], row["part_faces"][1],
            row["part_y"][0], row["part_y"][1], row["raw_pairs"], row["clusters"],
            row["depth_p50"], row["depth_p95"], row["depth_max"]))
    lines.append("")
    lines.append("## 空间簇（前 15，按原始对降序）")
    lines.append("")
    lines.append("| 簇 | 件对 | 高度带 | y 范围 | 原始对 | 占比 | p50 | p95 | max |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for c in r["cluster_rows"][:15]:
        lines.append("| %s | #%d×#%d | %s | %.2f–%.2f | %d | %.1f%% | %.2f | %.2f | %.2f |" % (
            c["cid"], c["part_ids"][0], c["part_ids"][1], c["band"], c["y_min"], c["y_max"],
            c["raw_pairs"], 100 * c["share"], c["depth_p50"], c["depth_p95"], c["depth_max"]))
    lines.append("")
    lines.append("## 按壳聚合（身体主件之外的维修单位）")
    lines.append("")
    lines.append("下面这张表才是工作量口径：身体（#%d）与 %d 个外来壳相碰，不是 48 个互不相干的问题。"
                 % (r.get("body_part"), len(r.get("shell_rows") or [])))
    lines.append("")
    lines.append("两套口径并列（同一批簇，两种分账）：**只算身体** = 「该壳 × 身体」；"
                 "**全伙伴** = 该壳与所有件的簇——排批前看后者，否则会漏掉「推开身体撞上第三个件」。")
    lines.append("")
    lines.append("| 簇数档 | 壳数（全伙伴） | 全伙伴对数 | 壳数（仅身体） | 仅身体对数 | 最深 |")
    lines.append("|---|---|---|---|---|---|")
    for k, v in (r.get("shell_buckets_all") or {}).items():
        v0 = (r.get("shell_buckets") or {}).get(k) or dict(shells=0, pairs=0, depth_max=0.0)
        if not v["shells"] and not v0["shells"]:
            continue
        lines.append("| %s | %d | %d | %d | %d | %.1f mm |" % (
            k, v["shells"], v["pairs"], v0["shells"], v0["pairs"], v["depth_max"]))
    lines.append("")
    lines.append("| 壳 | 面数 | y | 高度带 | 伙伴 | 全簇 | 全对数 | 身体簇 | 身体对数 | 最深 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for row in (r.get("shell_rows") or [])[:20]:
        lines.append("| #%d | %s | %.2f–%.2f | %s | %s | %d | %d | %d | %d | %.1f |" % (
            row["part"], row.get("faces"), row["y"][0], row["y"][1],
            "/".join(row.get("bands_all") or row["bands"]),
            ",".join("#%d" % p for p in (row.get("partners") or [])) or "—",
            row.get("clusters_all", row["clusters"]), row.get("pairs_all", row["pairs"]),
            row["clusters"], row["pairs"],
            max(row.get("depth_max_all") or 0, row["depth_max"])))
    lines.append("")
    lines.append("## 裁决")
    lines.append("")
    lines.append("**%s** —— %s（前三簇覆盖 %.1f%%，件对 %d，簇 %d）"
                 % (r["verdict"], r["verdict_reason"], 100 * r["top3_share"], r["part_pairs"], r["clusters"]))
    lines.append("")
    lines.append("覆盖率：前三簇 %.1f%%、前五簇 %.1f%%、前十簇 %.1f%%。"
                 % (100 * r["top3_share"],
                    100.0 * sum(c["raw_pairs"] for c in r["cluster_rows"][:5]) / tot,
                    100.0 * sum(c["raw_pairs"] for c in r["cluster_rows"][:10]) / tot))
    return "\n".join(lines) + "\n"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    pos, kv = [], {}
    a = list(argv or sys.argv[1:])
    i = 0
    while i < len(a):
        if a[i].startswith("--"):
            k = a[i][2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(a) and not a[i + 1].startswith("--"):
                v = a[i + 1]
                i += 1
            else:
                v = "1"
            kv[k.replace("-", "_")] = v
        else:
            pos.append(a[i])
        i += 1
    if not pos:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/si_cluster.py <x.obj> [--line-mm=5] [--radius-mm=10] [--outdir DIR]")
        return 2
    path = pos[0]
    if not os.path.exists(path):
        print("si_cluster: 找不到 %s" % path)
        return 2
    r = audit(path, line_mm=float(kv.get("line_mm", DEFAULT_LINE_MM)),
              radius_mm=float(kv.get("radius_mm", DEFAULT_RADIUS_MM)))
    print(render_report(r))
    if kv.get("outdir"):
        paths = write_outputs(r, os.path.abspath(kv["outdir"]))
        rep = os.path.join(os.path.abspath(kv["outdir"]), "clearance_cluster_report.md")
        with open(rep, "w", encoding="utf-8") as f:
            f.write(render_report(r))
        paths["clearance_cluster_report"] = rep
        for k, v in paths.items():
            print("→ %s: %s" % (k, v))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())