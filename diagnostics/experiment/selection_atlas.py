#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selection_atlas.py — 多版白模「选版冲突维度」空间定位图集（纯 Python，只读诊断）

## 为什么有这一件

`g1gate` / `s3gate` 只出全局计数与闸门判词，`si_split` 只落 top 件对，`topo_flow` 只落
前几个 hot face —— **没有一个输出把缺陷落到模型表面上**。纯数字能排出「P1 最优 v2、
P2/P3 最优 v1、UV 最优 v4」，却回答不了选版真正卡住的三件事：

  · 缺陷在**哪**（同一处厚穿模，还是全身散点）？
  · 露不露在**明面**（可见 / 藏在内侧）？
  · 「赢」是不是集中在一块（某个壳 1/3 的岛都挤在它身上）？

本工具把四个冲突维度 + 深穿可见性画到模型表面（逐多边形/逐面颜色场，正交 front/back）：

  P1 几何可用性 : 自穿模深度热图（`self_intersect` 全量证据 → 三角扇折回多边形取 max，mm）
  P1+ 深穿簇    : ≥线深穿按 10mm 半径空间聚类（复用 `si_cluster.cluster_points`），
                  射线第一命中判可见（复用 `selfint_visibility.visible_faces`＋`core.si_geom`）
  P2 布线拓扑   : 逐四边面几何畸变类别（`core.quadq`：warp 分档 / 翻面 sj<0 / 扭面）
  P3 可迁移性   : 焊后连通件随机着色（件数 / 最大件面数占比 / top3 / top5）
  P0 结构硬裁   : H1 身体整 / H2 脚独立 / H3 手↔身 / 裙独立（单源复用 g1_pick._structure），
                  连通件正视图叠加四条硬裁高度带（足/膝/裙/胸）与各带主导件号
  区带载荷      : 10 条身高带 × 版本矩阵（深穿面 / 折翻扭面 / 扭面，atlas_06）
  G2 UV 复杂度  : 逐面按「所属连通壳的 smart66 UV 岛数」上对数色标（`--uv-dir` 提供）

## 口径与限制

- 只读诊断：不改模型、不改任何闸门阈值、不写正式读数或指针；退出码只表达跑通/输入错。
- 投影是正交 + 按面心深度排序的画家算法（近似遮挡，不替代特写目检）。
- 可见性口径同 `selfint_visibility`：判的是「相交三角的面是否至少一个方向第一命中是
  自己」，不是穿透点本身；方向数 `--dirs` 默认 8，改方向数不可与旧读数横比。
- 深度是法向穿透深度（OBJ 单位按米 ×1000 → mm），不是 SDF 真深度。
- `--uv-dir` 约定文件名 `<stem>_smart66.obj`（smart66 重展件，面序须与原件一致）；
  缺 UV 时跳过 UV 面板并在总览格写「UV 未提供」，其余维度照出。

## 用法

    python _rigcheck/diagnostics/experiment/selection_atlas.py <v1.obj> <v2.obj> [...] --out OUTDIR
        [--labels v1,v2,...] [--uv-dir UVGEN_DIR] [--reuse] [--no-si]
        [--cluster-line-mm 5] [--radius-mm 10] [--dirs 8] [--json PATH] [--title 资产名]
        [--ref LABEL] [--match-mm 15] [--xcheck off|pml]

产物（OUTDIR）：`atlas_00_overview.png`、`atlas_01_self_intersect_depth.png`、
`atlas_01b_self_intersect_zoom.png`、`atlas_02_topology_defects.png`、
`atlas_03_components.png`、`atlas_04_uv_hotspot.png`、`atlas_05_deep_clusters_visibility.png`、
`atlas_06_zone_matrix.png`、`atlas_summary.json`（含 structure 硬裁 H1–H3 与 zones 高度带载荷）、
`atlas_report.md`（同批读数的文字版摘要：§0.1 排名/帕累托、§0.2 自动建议与残留可见簇清理优先级 + 分维度表 + 相对基准空间差异 + 热点带 + Top 簇 + 图索引）、
`atlas_ranking.json`（含 recommendation：前沿内无硬阻断→硬裁→支配数收敛的倾向版本 + 理由 + 残留清理）、
`atlas_faces.json`（每版 ≥线深穿多边形索引 [poly, depth_mm] + visible_deep 可见深穿子集 + 簇清单（含簇级 polys/visible_polys），供 Blender 按索引/簇选中复核）、
`atlas_crosscheck.json`（仅 `--xcheck pml`：PyMeshLab 自相交面选择核验 recall / 深度构成 / 深度=0 贴面面号）、
`atlas_07_diff_vs_ref.png`（各版相对 `--ref` 的深穿面空间差异，面心最近邻容差 `--match-mm`）；
缓存 `OUTDIR/_cache/<label>.pkl`。`--title` 给资产/批次名，写进每张图标题与报告大标题。
"""
from __future__ import annotations

import argparse
import os
import pickle
import sys
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(os.path.dirname(_HERE))
for _p in (_ROOT, _HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

TOOL = "selection_atlas"
REV = 4  # 4: 簇增 polys/visible_polys（簇级可选区）；3: visible_polys 与自动建议

DEFAULT_CLUSTER_LINE_MM = 5.0
DEFAULT_RADIUS_MM = 10.0
DEFAULT_DIRS = 8
DEFAULT_EPS = 1e-4
DEPTH_BINS = (0.5, 2.0, 5.0, 20.0, float("inf"))
DEPTH_COLS = ("#ffe89a", "#ffb347", "#f4582c", "#a50f15")
TOPO_COLS = {0: "#c9ccd1", 1: "#ffe08a", 2: "#f6a623", 3: "#e03131", 4: "#1c7ed6", 5: "#c2255c"}
BG = "#e9ebee"

_FONT_WARNINGS = []

_FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Black.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
)


def _pyplot():
    """延迟 import matplotlib（Agg）：只算数不画图的调用方不为出图付启动费。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager as fm
    for fp in _FONT_CANDIDATES:
        if os.path.exists(fp):
            try:
                fm.fontManager.addfont(fp)
            except Exception as ex:  # noqa: BLE001
                _FONT_WARNINGS.append(f"{fp}: {type(ex).__name__}")
    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK JP", "Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    return plt, matplotlib


# ============================================================ 纯计算核心（可单测）
def parse_obj_uv(path):
    """读带 vt 的 OBJ → (V, VT, F=[(vs, vts)])，vs/vts 均 0-based；保留多边形。"""
    V, VT, F = [], [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for ln in fh:
            if ln.startswith("v "):
                p = ln.split()
                V.append((float(p[1]), float(p[2]), float(p[3])))
            elif ln.startswith("vt "):
                p = ln.split()
                VT.append((float(p[1]), float(p[2])))
            elif ln.startswith("f "):
                vs, vts = [], []
                for tok in ln.split()[1:]:
                    a = tok.split("/")
                    vs.append(int(a[0]) - 1)
                    vts.append(int(a[1]) - 1 if len(a) > 1 and a[1] else -1)
                F.append((vs, vts))
    return np.asarray(V, float), np.asarray(VT, float), F


def face_areas(V, faces):
    """多边形面积（扇形叉积求和，凸/凹多边形按 Newell 范数的一半）。"""
    A = np.zeros(len(faces))
    V = np.asarray(V, float)
    for i, f in enumerate(faces):
        p = V[list(f)]
        s = np.cross(p[1:-1] - p[0], p[2:] - p[1:-1]).sum(axis=0)
        A[i] = 0.5 * float(np.linalg.norm(s))
    return A


def vertex_components(nv, faces):
    """顶点连通件标签（0..n-1）。"""
    from core.topo import UnionFind
    uf = UnionFind(int(nv))
    for f in faces:
        a = f[0]
        for b in f[1:]:
            uf.union(int(a), int(b))
    roots = np.array([uf.find(i) for i in range(int(nv))])
    _, comp = np.unique(roots, return_inverse=True)
    return comp


def uv_islands(F_uv):
    """面级 UV 岛并查（0..n_isl-1 编号）：共享同一条 (v, vt) 边才属同岛。"""
    from core.topo import UnionFind
    nf = len(F_uv)
    uf = UnionFind(nf)
    seen = {}
    for fi, (vs, vts) in enumerate(F_uv):
        m = len(vs)
        for k in range(m):
            a, b = k, (k + 1) % m
            va, vb, ta, tb = vs[a], vs[b], vts[a], vts[b]
            if va > vb:
                va, vb, ta, tb = vb, va, tb, ta
            key = (va, vb, min(ta, tb), max(ta, tb))
            prev = seen.get(key)
            if prev is None:
                seen[key] = fi
            else:
                uf.union(prev, fi)
    roots = np.array([uf.find(i) for i in range(nf)])
    _, isl = np.unique(roots, return_inverse=True)
    return isl


def poly_depth_from_evidence(nf, t2p, evidence, depth_key="depth", scale=1000.0):
    """自交证据 → 逐多边形 max 穿透深度（mm）。

    evidence: `self_intersect.check_file` 的 evidence 列表（face_a/face_b 为三角扇编号）；
    t2p: 三角 → 多边形映射（`core.si_geom.load_obj_tris` 返回的 tri2poly）。
    返回 (poly_depth (nf,) mm, depths (len(evidence),) mm)。face_b 缺失（退化）跳过。
    """
    poly_depth = np.zeros(int(nf))
    depths = []
    for e in evidence:
        if e.get("face_b") is None:
            continue
        d = float(e.get(depth_key) or 0.0) * float(scale)
        depths.append(d)
        for tri in (int(e["face_a"]), int(e["face_b"])):
            pi = int(t2p[tri])
            if d > poly_depth[pi]:
                poly_depth[pi] = d
    return poly_depth, np.asarray(depths, float)


def depth_hist(depths, bins=DEPTH_BINS):
    """分档计数（含零深度接触单独一档）：返回 dict。"""
    d = np.asarray(depths, float)
    out = {"pairs": int(len(d)), "zero_contact": int((d <= 0).sum())}
    names = ("lt2", "2_5", "mid_5_20", "ge20")
    for k, nm in enumerate(names):
        lo, hi = bins[k], bins[k + 1]
        out[nm] = int(((d >= lo) & (d < hi)).sum())
    out["deep_ge20"] = int((d >= 20).sum())
    out["max_mm"] = float(d.max()) if len(d) else 0.0
    out["p50_mm"] = float(np.percentile(d, 50)) if len(d) else 0.0
    out["p90_mm"] = float(np.percentile(d, 90)) if len(d) else 0.0
    return out


def _visible_face_map(V, tris, face_ids, dirs_n=DEFAULT_DIRS, eps=DEFAULT_EPS):
    """面 → 是否至少一个方向第一命中是自己（口径同 selfint_visibility.visible_faces）。"""
    from mesh import mesh_selfint_visibility as SV
    from core import si_geom
    face_ids = sorted({int(f) for f in face_ids})
    if not face_ids:
        return {}, np.zeros(0, bool)
    bbox = V.max(axis=0) - V.min(axis=0)
    diag = float(np.linalg.norm(bbox))
    R = 1.1 * diag if diag > 0 else 1.0
    dirs = si_geom.sphere_dirs(int(dirs_n))
    prep = si_geom.ray_prep(V, tris)
    vis = SV.visible_faces(V, tris, face_ids, dirs, R, eps=eps, prep=prep)
    seen = vis.any(axis=1)
    return {f: bool(s) for f, s in zip(face_ids, seen)}, seen


def deep_visibility_summary(evidence, depths, seen_map, line_mm=DEFAULT_CLUSTER_LINE_MM):
    """≥line_mm 与 ≥20mm 证据对的可见性汇总（对可见 = 任一相交面可见）。

    evidence 与 depths 必须逐项对齐（都是「face_b 非 None」过滤后的同一批）。
    """
    def _calc(lo):
        n = vis = 0
        for e, d in zip(evidence, depths):
            if float(d) < lo:
                continue
            n += 1
            if seen_map.get(int(e["face_a"]), False) or seen_map.get(int(e["face_b"]), False):
                vis += 1
        return {"pairs": n, "visible": vis, "hidden": n - vis,
                "visible_ratio": round(vis / n, 3) if n else None}
    return {"ge_line": _calc(line_mm), "ge20": _calc(20.0)}


def compute_clusters(V, evidence, depths, seen_map, label, *, line_mm=DEFAULT_CLUSTER_LINE_MM,
                     radius_mm=DEFAULT_RADIUS_MM, t2p=None):
    """≥line_mm 证据按空间连通簇去重：返回簇列表（按 pairs 降序）。

    t2p（三角→多边形索引）给出时，每簇附 `polys`（簇内 ≥line 深穿多边形）与 `visible_polys`（其中可见子集），
    可按簇直接选区清理；不给则为空列表。
    """
    from si.si_cluster import band_of, cluster_points
    ys = V[:, 1]
    y0, y1 = float(ys.min()), float(ys.max())
    span = (y1 - y0) or 1.0
    sel = [i for i, d in enumerate(depths) if d >= line_mm]
    if not sel:
        return []
    pts, meta = [], []
    for i in sel:
        e = evidence[i]
        pos = e.get("position")
        if pos is None or len(pos) < 3:
            continue
        p = [1000.0 * float(pos[0]), 1000.0 * float(pos[1]), 1000.0 * float(pos[2])]
        pts.append(p)
        meta.append((i, p, float(depths[i])))
    groups = cluster_points(pts, float(radius_mm))
    out = []
    for k, g in enumerate(groups):
        rows = [meta[j] for j in g]
        ds = [r[2] for r in rows]
        p_xyz = np.array([r[1] for r in rows])
        yn = [(r[1][1] / 1000.0 - y0) / span for r in rows]
        faces = set()
        for j in g:
            e = evidence[meta[j][0]]
            faces.add(int(e["face_a"]))
            faces.add(int(e["face_b"]))
        seen = [seen_map.get(f, False) for f in faces]
        ratio = float(np.mean(seen)) if seen else 0.0
        if t2p is not None:
            t2p_arr = np.asarray(t2p, int)
            polys = sorted({int(t2p_arr[f]) for f in faces})
            vpolys = sorted({int(t2p_arr[f]) for f in faces if seen_map.get(f, False)})
        else:
            polys, vpolys = [], []
        out.append({
            "cid": f"{label}-C{k + 1}",
            "pairs": len(rows),
            "depth_max_mm": round(max(ds), 2),
            "depth_p50_mm": round(float(np.median(ds)), 2),
            "y_norm": [round(min(yn), 3), round(max(yn), 3)],
            "band": band_of(float(np.median(yn))),
            "center_mm": [round(float(x), 1) for x in p_xyz.mean(axis=0)],
            "faces": len(faces),
            "seen_ratio": round(ratio, 3),
            "visible": bool(ratio >= 0.5),
            "polys": polys,
            "visible_polys": vpolys,
        })
    out.sort(key=lambda c: (-c["pairs"], -c["depth_max_mm"]))
    for i, c in enumerate(out):
        c["cid"] = f"{label}-C{i + 1}"
    return out


def compute_si_from_path(path, V, faces, tris, t2p, fcomp, label, *, cluster_line_mm=DEFAULT_CLUSTER_LINE_MM,
                         radius_mm=DEFAULT_RADIUS_MM, dirs_n=DEFAULT_DIRS, eps=DEFAULT_EPS):
    from tools.geometry import self_intersect as SI
    si = SI.check_file(path, max_candidates=None, max_report=10 ** 9)
    if len(tris) != int(si.get("triangles", -1)):
        raise ValueError("三角数对不上（%d vs %s）——多边形三角化顺序变了，先修口径再跑"
                         % (len(tris), si.get("triangles")))
    ev_all = [e for e in (si.get("evidence") or []) if e.get("face_b") is not None]
    poly_depth, depths = poly_depth_from_evidence(len(faces), t2p, ev_all)
    diag_mm = float(si.get("diag", 0.0)) * 1000.0
    hist = depth_hist(depths)

    tri_comp = fcomp[t2p]
    same = cross = 0
    for e in ev_all:
        if tri_comp[int(e["face_a"])] == tri_comp[int(e["face_b"])]:
            same += 1
        else:
            cross += 1
    st = dict(hist)
    st.update({"same": int(same), "cross": int(cross), "diag_mm": diag_mm,
               "evidence_truncated": bool(si.get("evidence_truncated"))})

    # 可见性 + 深穿簇：只对 ≥cluster_line_mm 的证据打射线（面级可见，口径同 selfint_visibility）
    sel_idx = [i for i, d in enumerate(depths) if d >= cluster_line_mm]
    sel_faces = []
    for i in sel_idx:
        e = ev_all[i]
        sel_faces += [int(e["face_a"]), int(e["face_b"])]
    seen_map, _seen = _visible_face_map(V, tris, sel_faces, dirs_n=dirs_n, eps=eps)
    visible_polys = sorted({int(t2p[int(t)]) for t, ok in seen_map.items() if ok})
    vis = deep_visibility_summary(ev_all, depths, seen_map, line_mm=cluster_line_mm)
    clusters = compute_clusters(V, ev_all, depths, seen_map, label, line_mm=cluster_line_mm,
                                radius_mm=radius_mm, t2p=t2p)
    st["visibility"] = vis
    st["cluster_line_mm"] = float(cluster_line_mm)
    st["radius_mm"] = float(radius_mm)
    st["dirs"] = int(dirs_n)
    st["clusters_n"] = len(clusters)
    return {"poly_depth": poly_depth, "si": st, "clusters": clusters, "visible_polys": visible_polys}


def compute_topology(V, faces):
    """四边面几何畸变逐面类别 + 汇总（`core.quadq` 唯一实现）。"""
    from core import quadq
    qi, Q = quadq.quad_index(faces)
    qf = quadq.quad_fields(V, Q)
    bt = quadq.warped_quad_mask(V, Q)
    warp, sj = qf["warp"], qf["sj_min"]
    st = {
        "faces_quad": int(qi.size),
        "warp_gt30": int((warp > 30).sum()), "warp_gt90": int((warp > 90).sum()),
        "bowtie": int(bt.sum()), "flipped": int((sj < 0).sum()),
        "sj_min": float(sj.min()) if sj.size else None,
        "warp_p95": float(np.percentile(warp, 95)) if warp.size else None,
        "warp_max": float(warp.max()) if warp.size else None,
    }
    fcat = np.zeros(len(faces), dtype=np.int8)
    if qi.size:
        fcat[qi[warp > 30]] = 1
        fcat[qi[warp > 60]] = 2
        fcat[qi[warp > 90]] = 3
        fcat[qi[np.less(sj, 0)]] = 4
        fcat[qi[bt]] = 5
    st["verdict"] = "PASS" if (st["bowtie"] == 0 and st["flipped"] == 0) else "FAIL"
    return st, fcat


def compute_components(V, faces):
    """焊后连通件：面级 relabel / 占比（面数口径，与 part_peek 的 faces 占比一致）。"""
    vcomp = vertex_components(len(V), faces)
    fcomp = vcomp[np.asarray([f[0] for f in faces], dtype=int)]
    uniq, fcomp_rel = np.unique(fcomp, return_inverse=True)
    cnt = np.bincount(fcomp_rel, minlength=len(uniq)).astype(float)
    share = cnt / cnt.sum()
    order = np.argsort(-share)
    return {"vcomp": vcomp, "fcomp": fcomp_rel, "n_comp": int(len(uniq)),
            "comp_share": share, "comp_order": order}


def compute_structure(V, faces, vcomp, fcomp_rel, n_comp):
    """结构硬裁 H1–H3 / 裙独立（单源复用 `g1_pick._structure`，不另抄高度带判法）。

    用本工具自己的连通件构造最小 pk（coords / vertex_comp / parts.faces），
    `_structure` 只看这些字段，件号与本工具 comp 编号一一对应，便于在连通件图上按号找。
    """
    from tools.gate import g1_pick
    cnt = np.bincount(fcomp_rel, minlength=n_comp)
    pk = {"coords": V, "vertex_comp": vcomp, "up_axis": "Y",
          "parts": [{"faces": int(c)} for c in cnt]}
    st = g1_pick._structure(pk)
    return {
        "H1_body_whole": bool(st["H1_body_whole"]),
        "H2_foot_loose": bool(st["H2_foot_loose"]),
        "H3_hand_on_body": bool(st["H3_hand_on_body"]),
        "skirt_loose": bool(st["skirt_loose"]),
        "body_comp": int(st["body"]),
        "band_comp": {k: (None if v is None else int(v)) for k, v in st["dom"].items()},
        "fingertip_comp": (None if st["fingertip_part"] is None else int(st["fingertip_part"])),
    }


def zone_profile(V, faces, poly_depth=None, fcat=None, f_isl=None, line_mm=DEFAULT_CLUSTER_LINE_MM,
                 n_bands=10):
    """按身高均分 n_bands 带，统计每带缺陷载荷（深穿面数 / 最深 mm / 折翻扭面 / 扭面 / UV 岛均值）。

    面归带按面顶点 y 均值（与 polygon 渲染一致，不做定点采样）；返回自下而上 n_bands 行。
    """
    ys = V[:, 1]
    y0, y1 = float(ys.min()), float(ys.max())
    H = (y1 - y0) or 1.0
    yc = np.array([float(V[list(f), 1].mean()) for f in faces])
    bi = np.clip(((yc - y0) / H * n_bands).astype(int), 0, n_bands - 1)
    rows = []
    for k in range(n_bands):
        m = bi == k
        row = {"band": f"{y0 + k * H / n_bands:.2f}-{y0 + (k + 1) * H / n_bands:.2f}",
               "polys": int(m.sum())}
        if poly_depth is not None:
            row["si_deep_polys"] = int(((poly_depth >= line_mm) & m).sum())
            row["si_max_mm"] = round(float(poly_depth[m].max()), 1) if m.any() else 0.0
        else:
            row["si_deep_polys"] = None
            row["si_max_mm"] = None
        if fcat is not None:
            row["warp90"] = int((((fcat >= 3) & m)).sum())
            row["bowtie"] = int((((fcat == 5) & m)).sum())
        else:
            row["warp90"] = None
            row["bowtie"] = None
        if f_isl is not None:
            row["uv_island_mean"] = round(float(f_isl[m].mean()), 1) if m.any() else None
        rows.append(row)
    return rows


def compute_uv(V, faces, uv_path):
    """smart66 对照件 → 每面所属几何壳的 UV 岛数（四版同色标由调用方取全局 max）。"""
    VU, _VTU, FUV = parse_obj_uv(uv_path)
    Fv = [list(vs) for vs, _ in FUV]
    if len(Fv) != len(faces):
        raise ValueError("UV 件面数 %d ≠ 原件面数 %d（%s）" % (len(Fv), len(faces), uv_path))
    isl = uv_islands(FUV)
    n_isl = int(isl.max() + 1) if len(isl) else 0
    vc2 = vertex_components(len(VU), Fv)
    fc2 = vc2[np.asarray([f[0] for f in Fv], dtype=int)]
    shell_cnt, shell_area = {}, {}
    Auv = face_areas(VU, Fv)
    for c in np.unique(fc2):
        m = fc2 == c
        shell_cnt[int(c)] = int(len(np.unique(isl[m])))
        shell_area[int(c)] = float(Auv[m].sum())
    f_isl = np.asarray([shell_cnt[int(c)] for c in fc2], dtype=float)
    hot = max(shell_cnt, key=lambda k: shell_cnt[k])
    st = {
        "islands": n_isl, "shells": len(shell_cnt),
        "hot_shell": int(hot), "hot_islands": int(shell_cnt[hot]),
        "hot_area_share": round(shell_area[hot] / float(Auv.sum()), 4) if Auv.sum() else None,
        "hot_face_share": round(float((fc2 == hot).mean()), 4),
        "median_shell_islands": float(np.median(list(shell_cnt.values()))) if shell_cnt else 0.0,
        "shell_islands": {int(k): int(v) for k, v in shell_cnt.items()},
    }
    return {"f_isl": f_isl, "uv": st}


def analyze_model(path, label, *, uv_path=None, with_si=True, cluster_line_mm=DEFAULT_CLUSTER_LINE_MM,
                  radius_mm=DEFAULT_RADIUS_MM, dirs_n=DEFAULT_DIRS, eps=DEFAULT_EPS):
    """单版全维度计算（纯函数，不落盘）。"""
    from core import si_geom
    V, faces, tris, t2p = si_geom.load_obj_tris(path)
    comp = compute_components(V, faces)
    topo, fcat = compute_topology(V, faces)
    structure = compute_structure(V, faces, comp["vcomp"], comp["fcomp"], comp["n_comp"])
    res = {"label": label, "path": os.path.abspath(path), "V": V, "F": faces, "tris": tris,
           "fcomp": comp["fcomp"], "n_comp": comp["n_comp"], "comp_share": comp["comp_share"],
           "comp_order": comp["comp_order"], "topo": topo, "fcat": fcat, "structure": structure}
    if uv_path and os.path.isfile(uv_path):
        try:
            res.update(compute_uv(V, faces, uv_path))
        except Exception as ex:  # noqa: BLE001 —— 单版 UV 失败不拖垮其它维度
            res["uv"] = None
            res["uv_error"] = str(ex)
    else:
        res["uv"] = None
    if with_si:
        res.update(compute_si_from_path(path, V, faces, tris, t2p, comp["fcomp"], label,
                                        cluster_line_mm=cluster_line_mm, radius_mm=radius_mm,
                                        dirs_n=dirs_n, eps=eps))
    else:
        res["si"] = None
        res["poly_depth"] = None
        res["clusters"] = []
    res["zones"] = zone_profile(V, faces, res.get("poly_depth"), fcat, res.get("f_isl"),
                                line_mm=cluster_line_mm, n_bands=10)
    return res


# ============================================================ 渲染
def _draw_mesh(ax, V, faces, facecolors, view="front", ylim=None, tight=False):
    """正交投影：front 从 +X 看（屏幕横 = -Z），back 从 -X 看（横 = +Z），竖 = Y。"""
    from matplotlib.collections import PolyCollection
    Zmul = -1.0 if view == "front" else 1.0
    P = V[:, [2, 1]] * np.array([Zmul, 1.0])
    polys = [P[list(f)] for f in faces]
    cx = V[np.asarray([f[0] for f in faces], dtype=int), 0]
    order = np.argsort(cx if view == "back" else -cx)  # 远→近
    pc = PolyCollection([polys[i] for i in order], facecolors=[facecolors[i] for i in order],
                        edgecolors="none", antialiaseds=False)
    ax.add_collection(pc)
    if tight:
        pad = 0.01
        ax.set_xlim(P[:, 0].min() - pad, P[:, 0].max() + pad)
        ax.set_ylim(P[:, 1].min() - pad, P[:, 1].max() + pad)
    else:
        ax.set_xlim(P[:, 0].min() - 0.03, P[:, 0].max() + 0.03)
        ax.set_ylim((-0.03, 1.03) if ylim is None else ylim)
    ax.set_aspect("equal")
    ax.axis("off")


def _gray_colors(n):
    return np.tile(np.array([0.80, 0.82, 0.85, 1.0]), (n, 1))


def _grid(ncols, nrows=2, panel_h=5.2):
    plt, _ = _pyplot()
    fig, axes = plt.subplots(nrows, ncols, figsize=(ncols * 3.6, nrows * panel_h + 1.1),
                             dpi=130, squeeze=False)
    fig.subplots_adjust(left=0.015, right=0.93 if nrows == 2 else 0.985, top=0.86, bottom=0.05,
                        wspace=0.05, hspace=0.12)
    return plt, fig, axes


def _with_title(title, body):
    return f"{title} · {body}" if title else body


def _si_colors(d):
    cols = _gray_colors(len(d["F"]))
    pd = d["poly_depth"]
    for k in range(len(DEPTH_COLS)):
        m = (pd >= DEPTH_BINS[k]) & (pd < DEPTH_BINS[k + 1])
        if m.any():
            import matplotlib
            cols[m] = matplotlib.colors.to_rgba(DEPTH_COLS[k])
    return cols


def fig_si(data, labels, out, title=""):
    plt, matplotlib = _pyplot()
    from matplotlib.colors import BoundaryNorm, ListedColormap
    bins = [0.5, 2, 5, 20, 1e9]
    cmap = ListedColormap(list(DEPTH_COLS))
    norm = BoundaryNorm(bins, len(DEPTH_COLS))
    n = len(labels)
    _p, fig, axes = _grid(n)
    fig.suptitle(_with_title(title, "图 1｜P1 几何可用性 · 自穿模深度空间定位（逐多边形 max 穿透深度 mm）"),
                 fontsize=18, fontweight="bold", y=0.975)
    fig.text(0.015, 0.925,
             "深红=≥20mm（深穿阻断线）｜橙红 5–20｜橙 2–5｜浅黄 0.5–2｜灰 无穿模；"
             "法向深度，来自 self_intersect 全量证据 → 三角扇折回多边形取 max",
             fontsize=10.5, color="#444")
    for j, lab in enumerate(labels):
        d = data[lab]
        cols_f = _si_colors(d)
        for i, view in enumerate(("front", "back")):
            ax = axes[i][j]
            ax.set_facecolor(BG)
            _draw_mesh(ax, d["V"], d["F"], cols_f, view)
            if i == 0:
                s = d["si"]
                tag = "BLOCKED" if s["deep_ge20"] > 0 else "PASS_WITH_LIMITS"
                ax.set_title(
                    f"{lab} · front 【{tag}】\n"
                    f"≥20mm {s['deep_ge20']}（max {s['max_mm']:.1f}mm）｜5–20 {s['mid_5_20']}｜2–5 {s['2_5']}\n"
                    f"同件 {100*s['same']/max(1, s['pairs']):.0f}%·跨件 {s['cross']}｜p50 {s['p50_mm']:.2f} p90 {s['p90_mm']:.2f}mm",
                    fontsize=8.6, pad=5, color=("#b2182b" if s["deep_ge20"] > 0 else "#222"))
            else:
                ax.set_title(f"{lab} · back", fontsize=11, pad=2)
    cax = fig.add_axes([0.945, 0.28, 0.014, 0.42])
    cb = fig.colorbar(matplotlib.cm.ScalarMappable(cmap=cmap, norm=norm), cax=cax,
                      ticks=[0.5, 2, 5, 20, 50], spacing="uniform")
    cb.ax.set_yticklabels(["0.5", "2", "5", "20", "50+"], fontsize=10)
    cb.set_label("穿透深度 mm", fontsize=11)
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def fig_si_zoom(data, labels, out, band=None, title=""):
    plt, matplotlib = _pyplot()
    from matplotlib.colors import BoundaryNorm, ListedColormap
    if band is None:
        # 自动带：≥5mm 证据最多的 0.12 高度窗（各版取并集后的最密 0.1 箱）
        hist = {}
        for lab in labels:
            d = data[lab]
            if d.get("clusters"):
                for c in d["clusters"]:
                    b = int(np.floor(float(np.median(c["y_norm"])) * 10))
                    hist[b] = hist.get(b, 0) + c["pairs"]
        if not hist:
            band = (0.45, 0.90)
        else:
            b = max(hist, key=lambda k: hist[k])
            band = (max(0.0, b / 10.0 - 0.05), min(1.05, b / 10.0 + 0.20))
    bins = [0.5, 2, 5, 20, 1e9]
    cmap = ListedColormap(list(DEPTH_COLS))
    norm = BoundaryNorm(bins, len(DEPTH_COLS))
    n = len(labels)
    _p, fig, axes = _grid(n, nrows=2, panel_h=3.4)
    fig.subplots_adjust(top=0.80)
    fig.suptitle(_with_title(title, f"图 1b｜P1 自穿模 · 深穿嫌疑带放大（y {band[0]:.2f}–{band[1]:.2f}）"),
                 fontsize=17, fontweight="bold", y=0.965)
    fig.text(0.015, 0.905, "同一坐标窗口裁切，同版同尺度；色标同 图1（≥20mm 深红为 SELF_INTERSECT 阻断线）",
             fontsize=10.5, color="#444")
    for j, lab in enumerate(labels):
        d = data[lab]
        cols_f = _si_colors(d)
        for i, view in enumerate(("front", "back")):
            ax = axes[i][j]
            ax.set_facecolor(BG)
            _draw_mesh(ax, d["V"], d["F"], cols_f, view, ylim=band)
            s = d["si"]
            ax.set_title(("front" if i == 0 else "back") +
                         f"｜≥20mm {s['deep_ge20']}｜5–20 {s['mid_5_20']}｜max {s['max_mm']:.1f}mm",
                         fontsize=9.2, pad=3)
            if i == 0:
                ax.text(0.01, 0.985, lab, transform=ax.transAxes, ha="left", va="top",
                        fontsize=14, fontweight="bold", color="#111")
    cax = fig.add_axes([0.945, 0.26, 0.014, 0.42])
    cb = fig.colorbar(matplotlib.cm.ScalarMappable(cmap=cmap, norm=norm), cax=cax,
                      ticks=[0.5, 2, 5, 20, 50], spacing="uniform")
    cb.ax.set_yticklabels(["0.5", "2", "5", "20", "50+"], fontsize=10)
    cb.set_label("穿透深度 mm", fontsize=11)
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def fig_cluster_visibility(data, labels, out, title=""):
    """图 5：深穿簇落点 + 可见性（红圈=外露，蓝叉=隐藏；圈径 ∝ √pairs；字=最深 mm）。"""
    plt, _ = _pyplot()
    n = len(labels)
    _p, fig, axes = _grid(n)
    _rad = (data[labels[0]].get("si") or {}).get("radius_mm", DEFAULT_RADIUS_MM)
    _lin = (data[labels[0]].get("si") or {}).get("cluster_line_mm", DEFAULT_CLUSTER_LINE_MM)
    fig.suptitle(_with_title(title, f"图 5｜P1+ 深穿簇落点 × 可见性（≥{_lin:g}mm，簇半径 {_rad:g}mm，射线第一命中口径）"),
                 fontsize=18, fontweight="bold", y=0.975)
    fig.text(0.015, 0.925,
             "只画 ≥线深穿的空间簇（复用 si_cluster.cluster_points）；红圈=可见面≥50%（外露）｜蓝叉=<50%（藏内侧）"
             "｜圈径∝√对数｜数字=该簇最深 mm；front 画 x≥0，back 画 x<0",
             fontsize=10.5, color="#444")
    for j, lab in enumerate(labels):
        d = data[lab]
        cols_g = _gray_colors(len(d["F"]))
        cl = d.get("clusters") or []
        s = d.get("si") or {}
        v = (s.get("visibility") or {}).get("ge_line") or {}
        for i, view in enumerate(("front", "back")):
            ax = axes[i][j]
            ax.set_facecolor(BG)
            _draw_mesh(ax, d["V"], d["F"], cols_g, view)
            sel = [c for c in cl if ((c["center_mm"][0] >= 0) == (view == "front"))]
            if sel:
                px = [(-c["center_mm"][2] / 1000.0 if view == "front" else c["center_mm"][2] / 1000.0) for c in sel]
                py = [c["center_mm"][1] / 1000.0 for c in sel]
                vis = np.array([c["visible"] for c in sel], bool)
                sz = np.array([max(14.0, 9.0 * np.sqrt(c["pairs"])) for c in sel])
                if vis.any():
                    ax.scatter(np.asarray(px)[vis], np.asarray(py)[vis], s=sz[vis], marker="o",
                               facecolors="none", edgecolors="#d7301f", linewidths=1.6, zorder=5)
                if (~vis).any():
                    ax.scatter(np.asarray(px)[~vis], np.asarray(py)[~vis], s=sz[~vis], marker="x",
                               c="#1f4e9c", linewidths=1.4, zorder=5)
                placed = []
                for c in sorted(sel, key=lambda z: -z["depth_max_mm"]):
                    if len(placed) >= 3:
                        break
                    cx = c["center_mm"][2] / (-1000.0 if view == "front" else 1000.0)
                    cy = c["center_mm"][1] / 1000.0
                    if any((cx - qx) ** 2 + (cy - qy) ** 2 < 0.06 ** 2 for qx, qy in placed):
                        continue  # 邻近重复标注会叠字，只留更深的那簇
                    placed.append((cx, cy))
                    ax.annotate(f"{c['depth_max_mm']:.0f}mm", (cx, cy),
                                xytext=(4, 3), textcoords="offset points", fontsize=7.5, color="#222",
                                bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none", alpha=0.72))
            if i == 0:
                ax.set_title(
                    f"{lab} · front\n≥{s.get('cluster_line_mm', 5):.0f}mm 对 {v.get('pairs', 0)}（可见 {v.get('visible', 0)}"
                    f" · 隐藏 {v.get('hidden', 0)}）｜簇 {len(cl)}\n"
                    f"可见簇 {sum(1 for c in cl if c['visible'])} · 隐藏簇 {sum(1 for c in cl if not c['visible'])}"
                    f"｜≥20mm 对 {((s.get('visibility') or {}).get('ge20') or {}).get('pairs', 0)}",
                    fontsize=8.6, pad=5)
            else:
                ax.set_title(f"{lab} · back", fontsize=11, pad=2)
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def fig_topo(data, labels, out, title=""):
    plt, matplotlib = _pyplot()
    from matplotlib.patches import Patch
    n = len(labels)
    _p, fig, axes = _grid(n)
    fig.suptitle(_with_title(title, "图 2｜P2 布线拓扑 · 逐面缺陷定位（四边面几何畸变，来自 core.quadq）"),
                 fontsize=18, fontweight="bold", y=0.975)
    fig.text(0.015, 0.925,
             "浅黄 warp 30–60°｜橙 60–90°｜红 >90° 折面｜蓝 翻面(sj<0)｜品红 扭面(蝶形, 对边相交)｜灰 正常；"
             "warp=四边面沿对角线两半法向夹角（非平面度），翘面多为大片缓坡，折面/翻面/扭面才是点状热点",
             fontsize=10.5, color="#444")
    for j, lab in enumerate(labels):
        d = data[lab]
        fc = np.array([matplotlib.colors.to_rgba(TOPO_COLS[int(c)]) for c in d["fcat"]])
        for i, view in enumerate(("front", "back")):
            ax = axes[i][j]
            ax.set_facecolor(BG)
            _draw_mesh(ax, d["V"], d["F"], fc, view)
            if i == 0:
                s = d["topo"]
                ax.set_title(
                    f"{lab} · front 【{s['verdict']}】\n"
                    f"扭面{s['bowtie']}｜翻面{s['flipped']}｜折面{s['warp_gt90']}｜翘面{s['warp_gt30']-s['warp_gt90']}\n"
                    f"四边面 {s['faces_quad']:,}｜sj_min {s['sj_min'] if s['sj_min'] is not None else float('nan'):.2f}"
                    f"｜warp p95 {s['warp_p95'] if s['warp_p95'] is not None else float('nan'):.1f}°",
                    fontsize=8.6, pad=5)
            else:
                ax.set_title(f"{lab} · back", fontsize=11, pad=2)
    handles = [Patch(fc=TOPO_COLS[1], label="warp 30–60°"), Patch(fc=TOPO_COLS[2], label="warp 60–90°"),
               Patch(fc=TOPO_COLS[3], label="warp >90° 折面"), Patch(fc=TOPO_COLS[4], label="翻面 sj<0"),
               Patch(fc=TOPO_COLS[5], label="扭面/蝶形"), Patch(fc=TOPO_COLS[0], label="正常/三角面")]
    fig.legend(handles=handles, loc="lower center", ncol=6, frameon=False, fontsize=10.5,
               bbox_to_anchor=(0.5, 0.005))
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def _comp_colors(n, order):
    """连通件配色（黄金角散色 + 最大件中性灰）。确定性：同一版本重复跑同色。"""
    import colorsys
    rng = np.random.default_rng(20261218)
    hues = (np.arange(n) * 0.61803398875 + 0.07) % 1.0
    rng.shuffle(hues)
    cols = np.zeros((n, 4))
    for k in range(n):
        r, g, b = colorsys.hsv_to_rgb(hues[k], 0.62, 0.93)
        cols[k] = (r, g, b, 1.0)
    cols[order[0]] = (0.82, 0.85, 0.89, 1.0)
    return cols


def _draw_struct_bands(ax, d, st):
    """在连通件正视图上叠加 g1_pick 的四条硬裁高度带（同源 BANDS），标出该带主导件号。"""
    from tools.gate.g1_pick import BANDS
    H = float(d["V"][:, 1].max()) or 1.0
    zh = {"foot": "足", "knee": "膝", "skirt": "裙", "chest": "胸"}
    dom = st.get("band_comp") or {}
    for nm, (lo, hi) in BANDS.items():
        ax.axhspan(lo * H, hi * H, color="#111", alpha=0.055, lw=0, zorder=4)
        cid = dom.get(nm)
        txt = "%s带→%s" % (zh.get(nm, nm), ("#%d" % cid) if cid is not None else "—")
        ax.text(0.985, (lo + hi) * 0.5 * H, txt, transform=ax.get_yaxis_transform(),
                ha="right", va="center", fontsize=6.8, color="#222", zorder=6,
                bbox=dict(boxstyle="round,pad=0.12", fc="white", ec="none", alpha=0.72))


def fig_components(data, labels, out, title=""):
    plt, _ = _pyplot()
    n = len(labels)
    _p, fig, axes = _grid(n)
    fig.suptitle(_with_title(title, "图 3｜P3 可迁移性 / P0 结构 · 连通件（焊后碎壳）随机着色定位"),
                 fontsize=18, fontweight="bold", y=0.975)
    fig.text(0.015, 0.925,
             "每种颜色 = 一个连通壳（不做语义分类）；同色成片=结构完整，五颜六色=碎件；"
             "数字：件数 · 最大件面数占比（灰=最大件）· top3/top5 累计",
             fontsize=10.5, color="#444")
    for j, lab in enumerate(labels):
        d = data[lab]
        ncomp = d["n_comp"]
        cols_comp = _comp_colors(ncomp, d["comp_order"])
        fc = cols_comp[d["fcomp"]]
        for i, view in enumerate(("front", "back")):
            ax = axes[i][j]
            ax.set_facecolor(BG)
            _draw_mesh(ax, d["V"], d["F"], fc, view)
            if i == 0:
                sh = d["comp_share"][d["comp_order"]]
                top5 = " / ".join(f"{100*x:.1f}%" for x in sh[:5])
                st = d.get("structure") or {}
                badge = ""
                if st:
                    badge = "\n" + " ".join(
                        "%s%s" % (nm, "√" if st.get(k) else "×") for nm, k in
                        (("H1身体整", "H1_body_whole"), ("H2脚独立", "H2_foot_loose"),
                         ("H3手↔身", "H3_hand_on_body"), ("裙独立", "skirt_loose")))
                ax.set_title(
                    f"{lab} · front\n连通件 {ncomp}｜最大(灰) {100*sh[0]:.1f}%｜top3 {100*sh[:3].sum():.1f}%\n"
                    f"top5 面数占比 {top5}{badge}",
                    fontsize=8.0, pad=5)
                if st:
                    _draw_struct_bands(ax, d, st)
            else:
                ax.set_title(f"{lab} · back", fontsize=11, pad=2)
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def fig_uv(data, labels, out, title=""):
    plt, matplotlib = _pyplot()
    from matplotlib.colors import LogNorm, LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("uvhot", ["#dfe7ef", "#a6cee3", "#41b6c4", "#2c7fb8", "#253494"])
    have = [lab for lab in labels if data[lab].get("uv")]
    vmax = max(float(data[lab]["f_isl"].max()) for lab in have) if have else 1.0
    norm = LogNorm(vmin=1, vmax=vmax)
    n = len(labels)
    _p, fig, axes = _grid(n)
    fig.suptitle(_with_title(title, "图 4｜G2 UV 复杂度 · smart66 岛密度空间定位（逐面按所属壳的 UV 岛数，log 色标）"),
                 fontsize=18, fontweight="bold", y=0.975)
    fig.text(0.015, 0.925,
             "颜色越深 = 该面所在连通壳被 66° Smart UV 切出的岛越多（壳内岛数，同批同色标）；"
             "同一个总量可能集中在某一块，也可能摊满全身",
             fontsize=10.5, color="#444")
    for j, lab in enumerate(labels):
        d = data[lab]
        u = d.get("uv")
        for i, view in enumerate(("front", "back")):
            ax = axes[i][j]
            ax.set_facecolor(BG)
            if not u:
                ax.text(0.5, 0.5, "UV 未提供\n（--uv-dir 下缺 <stem>_smart66.obj）", transform=ax.transAxes,
                        ha="center", va="center", fontsize=10, color="#666")
                ax.set_xlim(0, 1)
                ax.set_ylim(0, 1)
                ax.axis("off")
                continue
            fc = cmap(norm(np.clip(d["f_isl"], 1, vmax)))
            _draw_mesh(ax, d["V"], d["F"], fc, view)
            if i == 0:
                ax.set_title(
                    f"{lab} · front\n总岛 {u['islands']:,}｜热点壳 {u['hot_islands']:,}（该壳面积 {100*u['hot_area_share']:.1f}%）\n"
                    f"壳 {u['shells']}｜壳中位岛 {u['median_shell_islands']:.0f}｜热点占全模型 {100*u['hot_islands']/max(1, u['islands']):.1f}%",
                    fontsize=8.6, pad=5)
            else:
                ax.set_title(f"{lab} · back", fontsize=11, pad=2)
    if have:
        cax = fig.add_axes([0.945, 0.28, 0.014, 0.42])
        cb = fig.colorbar(matplotlib.cm.ScalarMappable(cmap=cmap, norm=norm), cax=cax,
                          ticks=[1, 10, 100, int(vmax)])
        cb.ax.set_yticklabels(["1", "10", "100", f"{int(vmax)}"], fontsize=10)
        cb.set_label("该壳 UV 岛数（对数）", fontsize=11)
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def fig_zone_matrix(data, labels, out, title=""):
    """高度带 × 版本缺陷载荷矩阵：10 条身高带 × 每版 3 列（深穿面 / 折翻扭面 / 扭面），格内数字为面数。"""
    plt, matplotlib = _pyplot()
    from matplotlib.colors import to_rgba
    metrics = (("si_deep_polys", "深穿面≥线", "Oranges", "#a63603"),
               ("warp90", "折/翻/扭面", "Reds", "#99000d"),
               ("bowtie", "扭面", "Purples", "#3f007d"))
    n = len(labels)
    nb = len(data[labels[0]].get("zones") or [])
    if nb == 0:
        return
    grid, texts = [], []
    for lab in labels:
        rows = data[lab]["zones"]
        for key, nm, cm, dark in metrics:
            grid.append([int(r.get(key) or 0) for r in rows])
            texts.append((lab, nm, cm, dark, key))
    M = np.asarray(grid, float).T[::-1]           # (nb, n*3)，顶部=最高带
    bands = [r["band"] for r in data[labels[0]]["zones"]][::-1]
    rgba = np.ones(M.shape + (4,))
    vmax = {}
    for j, (lab, nm, cm, dark, key) in enumerate(texts):
        vm = max(1.0, float(M[:, j].max()))
        vmax[j] = vm
        base = matplotlib.colormaps[cm]
        for i in range(M.shape[0]):
            rgba[i, j] = to_rgba(base(0.10 + 0.85 * (M[i, j] / vm)))
    fig, ax = plt.subplots(figsize=(max(9.0, 0.82 * M.shape[1] + 1.6), 0.48 * nb + 1.9), dpi=130)
    fig.subplots_adjust(left=0.10, right=0.99, top=0.80, bottom=0.10)
    ax.imshow(rgba, aspect="auto", interpolation="nearest")
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            v = int(M[i, j])
            dark_bg = M[i, j] / vmax[j] > 0.55
            ax.text(j, i, str(v), ha="center", va="center", fontsize=7.6,
                    color=("white" if dark_bg else "#222"))
    ax.set_yticks(range(nb))
    ax.set_yticklabels(bands, fontsize=8.5)
    ax.set_xticks(range(M.shape[1]))
    ax.set_xticklabels(["%s\n%s" % (lab, nm) for (lab, nm, _cm, _dk, _k) in texts],
                       fontsize=7.4, rotation=35, ha="right")
    ax.tick_params(length=0)
    for k in range(1, n):
        ax.axvline(3 * k - 0.5, color="white", lw=2.2)
    for spine in ax.spines.values():
        spine.set_visible(False)
    fig.suptitle(_with_title(title, "图 6｜高度带 × 版本 · 缺陷载荷矩阵（格内=面数；同指标跨版同色标）"),
                 fontsize=15.5, fontweight="bold", y=0.965)
    fig.text(0.10, 0.90, "自上而下为身高从头顶到脚底；深穿面=逐多边形 max 穿透≥线深；"
                         "折/翻/扭面=fcat≥3（含扭面）；扭面=fcat=5",
             fontsize=9.0, color="#444")
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def make_thumbs(data, labels, s, size=480):
    plt, matplotlib = _pyplot()
    from matplotlib.colors import LogNorm, LinearSegmentedColormap
    os.makedirs(s, exist_ok=True)
    have = [lab for lab in labels if data[lab].get("uv")]
    vmax = max(float(data[lab]["f_isl"].max()) for lab in have) if have else 1.0
    cmap_uv = LinearSegmentedColormap.from_list("uvhot", ["#dfe7ef", "#a6cee3", "#41b6c4", "#2c7fb8", "#253494"])
    norm_uv = LogNorm(vmin=1, vmax=vmax)
    for lab in labels:
        d = data[lab]
        maps = {}
        if d.get("si") is not None:
            maps["si"] = _si_colors(d)
        maps["topo"] = np.array([matplotlib.colors.to_rgba(TOPO_COLS[int(c)]) for c in d["fcat"]])
        maps["comp"] = _comp_colors(d["n_comp"], d["comp_order"])[d["fcomp"]]
        if d.get("uv"):
            maps["uv"] = cmap_uv(norm_uv(np.clip(d["f_isl"], 1, vmax)))
        for key, fc in maps.items():
            fig = plt.figure(figsize=(size / 100, size / 100), dpi=100)
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_facecolor("white")
            _draw_mesh(ax, d["V"], d["F"], fc, "front", tight=True)
            fig.savefig(os.path.join(s, f"{lab}_{key}.png"), facecolor="white")
            plt.close(fig)


def fig_overview(data, labels, out, thumbs, title=""):
    plt, _ = _pyplot()
    n = len(labels)
    fig, axes = plt.subplots(4, n, figsize=(n * 3.4, 4 * 2.6 + 1.2), dpi=120, squeeze=False)
    fig.subplots_adjust(left=0.035, right=0.985, top=0.90, bottom=0.02, wspace=0.04, hspace=0.10)
    fig.suptitle(_with_title(title, "选版冲突维度 · 空间定位总览（front）"), fontsize=19, fontweight="bold", y=0.975)
    fig.text(0.015, 0.935,
             "每格=同一维度跨版对比；数字只给排序，图给「缺陷在哪、可不可见」｜细图见 atlas_01..05",
             fontsize=10.5, color="#444")
    rows = [("P1 自穿模深度", "si"), ("P2 布线拓扑", "topo"), ("P3 连通件", "comp"), ("G2 UV 热点", "uv")]
    for j, lab in enumerate(labels):
        for i, (label, key) in enumerate(rows):
            ax = axes[i][j]
            ax.set_facecolor("white")
            fp = os.path.join(thumbs, f"{lab}_{key}.png")
            if os.path.exists(fp):
                ax.imshow(plt.imread(fp))
            else:
                ax.text(0.5, 0.5, "—", ha="center", va="center", fontsize=16, color="#888")
            ax.axis("off")
            if i == 0:
                ax.set_title(lab, fontsize=15, fontweight="bold", pad=3)
            if j == 0:
                ax.text(-0.03, 0.5, label, transform=ax.transAxes, rotation=90,
                        ha="right", va="center", fontsize=13, fontweight="bold", color="#222")
    fig.savefig(out, facecolor="white")
    plt.close(fig)


# ============================================================ 编排 / CLI
def _deep_centroids(d, line_mm):
    """该版 ≥line 深穿多边形的面心（mm 单位，世界系：高 Y / 前后 X / 左右 Z）。"""
    pd = d.get("poly_depth")
    if pd is None:
        return None, None
    V, F = d["V"], d["F"]
    idx = np.where(pd >= line_mm)[0]
    if idx.size == 0:
        return idx, np.zeros((0, 3), dtype=float)
    cen = np.array([V[list(F[i])].mean(axis=0) for i in idx], dtype=float) * 1000.0
    return idx, cen


def _band_labels(V, n_bands=10):
    ys = V[:, 1]
    y0, y1 = float(ys.min()), float(ys.max())
    H = (y1 - y0) or 1.0
    return [f"{y0 + k * H / n_bands:.2f}-{y0 + (k + 1) * H / n_bands:.2f}" for k in range(n_bands)], y0, H


def _band_counts(y_mm, V, n_bands=10):
    labels, y0, H = _band_labels(V, n_bands)
    if y_mm.size == 0:
        return [[lb, 0] for lb in labels]
    y = y_mm / 1000.0
    bi = np.clip(((y - y0) / H * n_bands).astype(int), 0, n_bands - 1)
    cnt = np.bincount(bi, minlength=n_bands)
    return [[labels[k], int(cnt[k])] for k in range(n_bands)]


def spatial_diff(ref_d, cand_d, line_mm=DEFAULT_CLUSTER_LINE_MM, match_mm=15.0, n_bands=10):
    """候选版相对基准版的 ≥line 深穿面空间差异（面心最近邻匹配，容差 match_mm）。

    不作逐面下标对拍（各版三角化不同）；返回候选侧逐面类别数组 cand_cat（0 无 / 1 共有 / 2 新增）
    与基准独有点坐标，供 fig_diff 与报告共用。
    """
    r_idx, r_c = _deep_centroids(ref_d, line_mm)
    c_idx, c_c = _deep_centroids(cand_d, line_mm)
    if r_c is None or c_c is None:
        return None
    if r_c.size and c_c.size:
        dm = np.linalg.norm(c_c[:, None, :] - r_c[None, :, :], axis=2)
        c_near = dm.min(axis=1) <= match_mm
        r_near = dm.min(axis=0) <= match_mm
    else:
        c_near = np.zeros(c_c.shape[0], bool)
        r_near = np.zeros(r_c.shape[0], bool)
    cand_cat = np.zeros(len(cand_d["F"]), dtype=np.int8)
    if c_idx.size:
        cand_cat[c_idx[c_near]] = 1
        cand_cat[c_idx[~c_near]] = 2
    add_c = c_c[~c_near] if c_c.size else np.zeros((0, 3))
    rem_c = r_c[~r_near] if r_c.size else np.zeros((0, 3))
    s_r, s_c = ref_d.get("si") or {}, cand_d.get("si") or {}
    both = bool(s_r) and bool(s_c)
    d_pairs = (s_c.get("pairs", 0) - s_r.get("pairs", 0)) if both else None
    d_ge20 = (s_c.get("deep_ge20", 0) - s_r.get("deep_ge20", 0)) if both else None
    d_max = (s_c.get("max_mm", 0.0) - s_r.get("max_mm", 0.0)) if both else None
    return {"match_mm": float(match_mm), "line_mm": float(line_mm),
            "ref_deep": int(r_idx.size), "cand_deep": int(c_idx.size),
            "matched": int(c_near.sum()), "added": int((~c_near).sum()), "removed": int((~r_near).sum()),
            "delta_pairs": d_pairs, "delta_deep_ge20": d_ge20,
            "delta_max_mm": None if d_max is None else round(float(d_max), 2),
            "added_bands": _band_counts(add_c[:, 1], cand_d["V"], n_bands),
            "removed_bands": _band_counts(rem_c[:, 1], ref_d["V"], n_bands),
            "cand_cat": cand_cat, "added_centers": add_c, "removed_centers": rem_c}


def fig_diff(data, labels, out, diffs, ref, title=""):
    """图 7：各版相对基准版的 ≥线深穿面空间差异（红=候选新增 / 蓝叉=基准独有 / 紫=共有）。"""
    plt, _ = _pyplot()
    n = len(labels)
    _p, fig, axes = _grid(n)
    d0 = diffs.get(labels[0]) or {}
    line_mm = d0.get("line_mm", DEFAULT_CLUSTER_LINE_MM)
    match_mm = d0.get("match_mm", 15.0)
    fig.suptitle(_with_title(title, f"图 7｜相对基准 {ref} 的深穿面空间差异（≥{line_mm:g}mm，面心匹配容差 {match_mm:g}mm）"),
                 fontsize=18, fontweight="bold", y=0.975)
    fig.text(0.015, 0.925,
             "红圈=候选有、基准无（新增深穿）｜蓝叉=基准有、候选无（移除/修掉）｜紫点=双方共有；"
             "逐版独立三角化，不做面下标对拍，只比空间位置；front 画 x≥0，back 画 x<0",
             fontsize=10.5, color="#444")
    for j, lab in enumerate(labels):
        d = data[lab]
        cols_g = _gray_colors(len(d["F"]))
        df = diffs.get(lab)
        for i, view in enumerate(("front", "back")):
            ax = axes[i][j]
            ax.set_facecolor(BG)
            _draw_mesh(ax, d["V"], d["F"], cols_g, view)
            flip = -1000.0 if view == "front" else 1000.0
            if lab == ref:
                _ri, rc = _deep_centroids(d, line_mm)
                rc = rc if rc is not None else np.zeros((0, 3))
                if rc.size:
                    m = (rc[:, 0] >= 0) == (view == "front")
                    if m.any():
                        ax.scatter(rc[m, 2] / flip, rc[m, 1] / 1000.0, s=10, c="#6a3d9a", alpha=0.55, zorder=5)
            elif df:
                add, rem = df["added_centers"], df["removed_centers"]
                common = np.where(df["cand_cat"] == 1)[0]
                if common.size:
                    Vc, Fc = d["V"], d["F"]
                    pts = np.array([Vc[list(Fc[k])].mean(axis=0) for k in common]) * 1000.0
                    m = (pts[:, 0] >= 0) == (view == "front")
                    if m.any():
                        ax.scatter(pts[m, 2] / flip, pts[m, 1] / 1000.0, s=8, c="#6a3d9a", alpha=0.45, zorder=5)
                if rem.size:
                    m = (rem[:, 0] >= 0) == (view == "front")
                    if m.any():
                        ax.scatter(rem[m, 2] / flip, rem[m, 1] / 1000.0, s=26, marker="x", c="#1f4e9c",
                                   linewidths=1.4, zorder=6)
                if add.size:
                    m = (add[:, 0] >= 0) == (view == "front")
                    if m.any():
                        ax.scatter(add[m, 2] / flip, add[m, 1] / 1000.0, s=24, facecolors="none",
                                   edgecolors="#d7301f", linewidths=1.5, zorder=7)
            if i == 0:
                if lab == ref or not df:
                    mx = (d.get("si") or {}).get("max_mm", 0.0)
                    nd = int(df["ref_deep"]) if df else 0
                    ax.set_title(f"{lab} · 基准版\n深穿面 {nd}（≥{line_mm:g}mm）｜最深 {mx:.1f}mm", fontsize=8.6, pad=5)
                else:
                    dp = "—" if df["delta_pairs"] is None else f"{df['delta_pairs']:+d}"
                    dm = "—" if df["delta_max_mm"] is None else f"{df['delta_max_mm']:+.1f}mm"
                    ax.set_title(f"{lab} vs {ref}\n深穿面 {df['cand_deep']} vs {df['ref_deep']}"
                                 f"｜新增 {df['added']} · 移除 {df['removed']} · 共有 {df['matched']}\n"
                                 f"Δ对数 {dp} · Δ最深 {dm}", fontsize=8.6, pad=5)
            else:
                ax.set_title(f"{lab} · back", fontsize=11, pad=2)
    fig.savefig(out, facecolor="white")
    plt.close(fig)


def rank_models(data, labels, line_mm=DEFAULT_CLUSTER_LINE_MM):
    """跨版指标排名 + 帕累托前沿（全部指标越小越好；不替代硬裁）。"""
    defs = [
        ("si_max_mm", "P1 最深 mm", lambda d: None if not d.get("si") else round(float(d["si"]["max_mm"]), 2)),
        ("si_ge20", "P1 ≥20mm 对数", lambda d: None if not d.get("si") else int(d["si"]["deep_ge20"])),
        ("si_p90_mm", "P1 p90 mm", lambda d: None if not d.get("si") else round(float(d["si"]["p90_mm"]), 2)),
        ("topo_bad", "P2 严重面（扭+翻）",
         lambda d: int((d.get("topo") or {}).get("bowtie", 0) + (d.get("topo") or {}).get("flipped", 0))),
        ("n_comp", "P3 连通件数", lambda d: int(d["n_comp"])),
        ("uv_islands", "G2 UV 岛数", lambda d: None if not d.get("uv") else int(d["uv"]["islands"])),
    ]
    metrics, values = [], {lab: {} for lab in labels}
    for key, name, fn in defs:
        vals = {lab: fn(data[lab]) for lab in labels}
        if any(v is None for v in vals.values()):
            continue
        metrics.append({"key": key, "label": name})
        for lab in labels:
            values[lab][key] = vals[lab]
    winners = {}
    for m in metrics:
        k = m["key"]
        best = min(values[lab][k] for lab in labels)
        winners[k] = [lab for lab in labels if values[lab][k] == best]
    pareto = []
    for lab in labels:
        dominated = False
        for o in labels:
            if o == lab:
                continue
            le = all(values[o][m["key"]] <= values[lab][m["key"]] for m in metrics)
            lt = any(values[o][m["key"]] < values[lab][m["key"]] for m in metrics)
            if le and lt:
                dominated = True
                break
        if not dominated:
            pareto.append(lab)
    return {"metrics": metrics, "values": values, "winners": winners, "pareto": pareto}


def recommend_model(data, labels, ranking=None, line_mm=DEFAULT_CLUSTER_LINE_MM):
    """机器初筛建议（不替人拍板）：前沿内按 无≥20mm阻断 → 硬裁失败少 → 严格支配数多 → 指标字典序 取一版。

    返回 dict：label（倾向版本）、frontier、dominates（被其严格支配的版本）、blockers（每版 ≥20mm 对数，无 SI 记 None）、
    hard_fail（每版未过的硬裁中文项）、basis（理由句列表）、residual_visible（推荐版可见深穿簇 Top8 清理清单）。
    """
    if ranking is None or not ranking.get("metrics"):
        ranking = rank_models(data, labels, line_mm=line_mm)
    metrics = ranking.get("metrics") or []
    values = ranking.get("values") or {}
    frontier = list(ranking.get("pareto") or [])
    hard_flags = [("H1_body_whole", "H1 身体整"), ("H2_foot_loose", "H2 脚独立"),
                  ("H3_hand_on_body", "H3 手↔身"), ("skirt_loose", "裙独立")]
    hard_fail, blockers = {}, {}
    for lab in labels:
        st = data[lab].get("structure") or {}
        hard_fail[lab] = [name for k, name in hard_flags if k in st and not st.get(k)]
        si = data[lab].get("si")
        blockers[lab] = None if si is None else int(si.get("deep_ge20", 0))

    def dominates_map():
        out = {}
        for lab in labels:
            wins = []
            for o in labels:
                if o == lab or not metrics:
                    continue
                le = all(values[lab][m["key"]] <= values[o][m["key"]] for m in metrics)
                lt = any(values[lab][m["key"]] < values[o][m["key"]] for m in metrics)
                if le and lt:
                    wins.append(o)
            out[lab] = wins
        return out

    dom_map = dominates_map()
    order = ["si_max_mm", "si_ge20", "si_p90_mm", "topo_bad", "n_comp", "uv_islands"]
    present = [m["key"] for m in metrics]
    keys_sorted = [k for k in order if k in present] + [k for k in present if k not in order]

    def sort_key(lab):
        return (1 if (blockers[lab] or 0) > 0 else 0, len(hard_fail[lab]), -len(dom_map[lab]),
                tuple(values[lab][k] for k in keys_sorted), labels.index(lab))

    cands = frontier or list(labels)
    chosen = min(cands, key=sort_key)
    winners = ranking.get("winners") or {}
    won = [m["label"] for m in metrics if chosen in winners.get(m["key"], [])]
    basis = []
    if dom_map[chosen]:
        basis.append("在帕累托前沿中严格支配 " + "、".join(dom_map[chosen]) + "（各项不劣且至少一项更优）")
    if won:
        basis.append("最优/并列最优：" + "、".join(won))
    other_blk = {lab: blockers[lab] for lab in labels if lab != chosen and (blockers[lab] or 0) > 0}
    if blockers[chosen] == 0 and other_blk:
        basis.append("无 ≥20mm 深穿阻断（" + "、".join(f"{k} 有 {v} 对" for k, v in other_blk.items()) + "）")
    if blockers[chosen] is None:
        basis.append("未计算自穿模（--no-si），建议仅基于拓扑/UV/连通件与硬裁")
    if not basis:
        basis.append("前沿候选按 无硬阻断→硬裁→支配数→指标字典序 收敛")
    cl = [c for c in (data[chosen].get("clusters") or []) if c.get("visible")]
    cl.sort(key=lambda c: (-float(c["depth_max_mm"]), -int(c["pairs"]), c["cid"]))
    residual = [{"cid": c["cid"], "depth_max_mm": c["depth_max_mm"], "pairs": c["pairs"], "faces": c["faces"],
                 "band": c["band"], "seen_ratio": c["seen_ratio"], "y_norm": c["y_norm"],
                 "polys": c.get("polys") or [], "visible_polys": c.get("visible_polys") or []} for c in cl[:8]]
    return {"label": chosen, "frontier": frontier, "dominates": dom_map[chosen], "blockers": blockers,
            "hard_fail": hard_fail, "basis": basis, "residual_visible": residual,
            "n_residual_visible_clusters": len(cl)}


def _b(flag):
    return "√" if flag else "×"


def _tri_centroids_mm(V, faces):
    """OBJ 扇形三角化后的三角面心（mm）与所属多边形索引。"""
    Vm = np.asarray(V, float) * 1000.0
    cs, owner = [], []
    for i, f in enumerate(faces):
        for k in range(1, len(f) - 1):
            cs.append((Vm[f[0]] + Vm[f[k]] + Vm[f[k + 1]]) / 3.0)
            owner.append(i)
    if not cs:
        return np.zeros((0, 3), float), np.zeros(0, int)
    return np.asarray(cs, float), np.asarray(owner, int)


def _map_points_to_polys(points_mm, V, faces, tol_mm=2.0):
    """把外部检测给出的面心点（mm）映射回最近的面心所属多边形（网格哈希，容差 tol_mm；未命中 -1）。"""
    pts = np.asarray(points_mm, float)
    if pts.size == 0:
        return np.zeros(0, int)
    cs, owner = _tri_centroids_mm(V, faces)
    cell = max(float(tol_mm), 1e-6)
    grid = {}
    for i, c in enumerate(cs):
        grid.setdefault((int(np.floor(c[0] / cell)), int(np.floor(c[1] / cell)), int(np.floor(c[2] / cell))), []).append(i)
    out = np.full(len(pts), -1, int)
    tol2 = float(tol_mm) ** 2
    for k, p in enumerate(pts):
        kx, ky, kz = int(np.floor(p[0] / cell)), int(np.floor(p[1] / cell)), int(np.floor(p[2] / cell))
        best, bd = -1, tol2
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for j in grid.get((kx + dx, ky + dy, kz + dz), ()):
                        d2 = float(np.sum((cs[j] - p) ** 2))
                        if d2 <= bd:
                            bd, best = d2, j
        if best >= 0:
            out[k] = int(owner[best])
    return out


def crosscheck_pml(models, labels, data, line_mm=DEFAULT_CLUSTER_LINE_MM, match_mm=2.0):
    """可选外部对拍：PyMeshLab 自相交面选择 vs 本工具逐多边形深度（只读，不改任何读数）。

    PyMeshLab 在三角化网格上给出「是否相交」的面集（无深度概念）；映射回本工具多边形后统计：
    ≥line 深穿面的外部确认率 recall、任意相交面 recall、IoU(any)、外部判交面的深度构成与深度=0 的贴面面号。
    未安装 pymeshlab 时抛 RuntimeError（由调用方决定降级或报错）。
    """
    try:
        import pymeshlab as ml
    except ImportError as ex:
        raise RuntimeError("未安装 pymeshlab（pip install pymeshlab）；可去掉 --xcheck pml 继续") from ex
    out = {"tool": "pymeshlab.compute_selection_by_self_intersections_per_face",
           "line_mm": float(line_mm), "match_mm": float(match_mm)}
    for path, lab in zip(models, labels):
        d = data[lab]
        pd = d.get("poly_depth")
        if pd is None:
            out[lab] = None
            continue
        ms = ml.MeshSet()
        ms.load_new_mesh(path)
        ms.compute_selection_by_self_intersections_per_face()
        m = ms.current_mesh()
        sel = m.face_selection_array()
        fi = m.face_matrix()
        vv = m.vertex_matrix()
        idx = np.where(sel)[0]
        cen = vv[fi[idx]].mean(axis=1) * 1000.0 if idx.size else np.zeros((0, 3))
        polys = _map_points_to_polys(cen, d["V"], d["F"], tol_mm=match_mm)
        valid = polys >= 0
        ext = np.zeros(len(d["F"]), bool)
        ext[polys[valid]] = True
        ours_any = pd > 0.0
        ours5 = pd >= float(line_mm)
        inter_any = int((ext & ours_any).sum())
        inter5 = int((ext & ours5).sum())
        n5 = int(ours5.sum())
        nany = int(ours_any.sum())
        zero = ext & (pd == 0.0)
        out[lab] = {
            "n_polys": int(len(d["F"])), "n_sel_tris": int(idx.size), "n_mapped_tris": int(valid.sum()),
            "n_ext_polys": int(ext.sum()),
            "n_ours_ge_line": n5, "n_ours_any": nany,
            "inter_ge_line": inter5, "inter_any": inter_any,
            "recall_ge_line": round(inter5 / n5, 4) if n5 else None,
            "recall_any": round(inter_any / nany, 4) if nany else None,
            "iou_any": round(inter_any / max(1, int((ext | ours_any).sum())), 4),
            "ext_shallow": int((ext & (pd > 0.0) & (pd < float(line_mm))).sum()),
            "ext_zero_depth": int(zero.sum()),
            "ext_zero_faces": sorted(int(i) for i in np.where(zero)[0]),
        }
    return out


def write_faces_index(data, labels, out, line_mm=DEFAULT_CLUSTER_LINE_MM):
    """导出 `atlas_faces.json`：每版 ≥line 深穿多边形索引 + 最深 mm（按深度降序）、≥20mm 子集与簇清单。

    多边形索引 = OBJ 面顺序（0-based）；供 Blender 等工具按索引选中复核/清理（见 `atlas_faces.json` 顶部说明）。
    """
    from proc_io import write_json
    res = {"line_mm": float(line_mm),
           "note": "poly = 0-based polygon index in the input OBJ face order; depth_mm = per-polygon max penetration depth; "
                   "visible_deep = subset whose face is seen in >=1 visibility ray direction; "
                   "clusters carry y_norm/seen_ratio and polys/visible_polys (cluster-level polygon selection)"}
    for lab in labels:
        d = data[lab]
        pd = d.get("poly_depth")
        if pd is None:
            res[lab] = None
            continue
        rows = sorted([[int(i), round(float(pd[i]), 2)] for i in np.where(pd >= float(line_mm))[0]],
                      key=lambda x: (-x[1], x[0]))
        vp = {int(x) for x in (d.get("visible_polys") or [])}
        vrows = [[i, v] for i, v in rows if i in vp]
        res[lab] = {
            "path": d.get("path"), "n_polys": int(len(d["F"])),
            "deep_ge_line": rows,
            "deep_ge20": [[i, v] for i, v in rows if v >= 20.0],
            "visible_deep": vrows,
            "n_visible_deep": len(vrows),
            "clusters": [{"cid": c["cid"], "depth_max_mm": c["depth_max_mm"], "pairs": c["pairs"],
                          "center_mm": c["center_mm"], "y_norm": c.get("y_norm"), "seen_ratio": c.get("seen_ratio"),
                          "visible": bool(c["visible"]), "band": c["band"],
                          "polys": c.get("polys") or [], "visible_polys": c.get("visible_polys") or []}
                         for c in (d.get("clusters") or [])],
        }
    dst = os.path.join(out, "atlas_faces.json")
    write_json(dst, res, indent=1)
    return dst


def write_report(data, labels, out, title="", diffs=None, ref=None, ranking=None, xcheck=None):
    """把同一批数值写成可读的 atlas_report.md（图的文字版摘要，便于贴说明/评审引用）。"""
    from proc_io import atomic_write_text
    d0 = data[labels[0]]
    si0 = d0.get("si") or {}
    lines = []
    t = title or "多版白模"
    lines.append(f"# {t} · 选版冲突定位摘要")
    lines.append("")
    lines.append(f"> 由 `_rigcheck/diagnostics/experiment/selection_atlas.py`（REV {REV}）生成。数字给排序与定位，图给「缺陷在哪、"
                 "露不露在明面」。只读诊断，不改闸门阈值与正式读数。")
    lines.append("> 口径：深度 = 法向穿透深度 mm（三角扇折回多边形取 max）；可见性 = 相交三角面在 "
                 f"{si0.get('dirs', DEFAULT_DIRS)} 个球面方向中至少一个第一命中是自己（同 `selfint_visibility`）；"
                 f"深穿簇 = ≥{si0.get('cluster_line_mm', DEFAULT_CLUSTER_LINE_MM):g}mm 证据按 "
                 f"{si0.get('radius_mm', DEFAULT_RADIUS_MM):g}mm 半径空间连通聚类。")
    lines.append("")
    lines.append("## 0. 输入")
    for lab in labels:
        lines.append(f"- **{lab}**：`{data[lab].get('path', '')}`")
    lines.append("")
    if ranking and ranking.get("metrics"):
        lines.append("### 0.1 维度排名与帕累托前沿（先看这张）")
        lines.append("")
        lines.append("全部指标**越小越好**；★=该列最优；帕累托=不被任何其它版在所有指标上同时不劣且至少一项更优所支配。"
                     "只做候选收敛，不替代硬裁，也不替人拍板。")
        lines.append("")
        hdr = "| 版本 | " + " | ".join(m["label"] for m in ranking["metrics"]) + " | 帕累托 |"
        lines.append(hdr)
        lines.append("|---" * (len(ranking["metrics"]) + 2) + "|")
        for lab in labels:
            cells = []
            for m in ranking["metrics"]:
                v = ranking["values"][lab][m["key"]]
                star = "★" if lab in ranking["winners"][m["key"]] else ""
                cells.append(f"{v}{star}")
            lines.append(f"| {lab} | " + " | ".join(cells) + f" | {'√' if lab in ranking['pareto'] else '—'} |")
        lines.append("")
        rec = ranking.get("recommendation") or recommend_model(data, labels, ranking=ranking)
        lines.append("### 0.2 自动建议（机器初筛，不替人拍板）")
        lines.append("")
        lines.append(f"- **倾向选 `{rec['label']}`**：" + "；".join(rec["basis"]) + "。")
        hf = "；".join(
            f"{lab} 未过 [{'、'.join(rec['hard_fail'][lab])}]"
            for lab in labels if (rec.get("hard_fail") or {}).get(lab))
        if hf:
            lines.append(f"- 硬裁未过（全版本共性问题不算选版差异，但须在后续流程解决）：{hf}。")
        rv = rec.get("residual_visible") or []
        if rv:
            lines.append(f"- **推荐版残留可见深穿簇**（共 {rec.get('n_residual_visible_clusters', len(rv))} 个，"
                         f"Top {len(rv)} 按最深降序；清理面号见 `atlas_faces.json` 的 `visible_deep`）：")
            lines.append("")
            lines.append("| 簇 | 最深 mm | 对数 | 面数 | 高度带(y_norm) | 可见面占比 | 可见面号样例（前 5） |")
            lines.append("|---|---|---|---|---|---|---|")
            for c in rv:
                yn = c.get("y_norm") or [0, 0]
                vt = c.get("visible_polys") or c.get("polys") or []
                sample = ",".join(str(x) for x in vt[:5]) + ("…" if len(vt) > 5 else "")
                lines.append(f"| {c['cid']} | {c['depth_max_mm']:.2f} | {c['pairs']} | {c['faces']} | "
                             f"{yn[0]:.2f}–{yn[1]:.2f} {c['band']} | {c['seen_ratio']:.2f} | {sample or '—'} |")
            lines.append("")

    # 1 SI
    lines.append("## 1. P1 自穿模（几何可用性）")
    lines.append("")
    lines.append("| 版本 | 对数 | ≥20mm | 5–20mm | 2–5mm | <2mm | 零深度接触 | 最深 mm | p50 / p90 mm | 同件 / 跨件 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for lab in labels:
        q = data[lab].get("si")
        if not q:
            lines.append(f"| {lab} | — | — | — | — | — | — | — | — | — |")
            continue
        lines.append(f"| {lab} | {q['pairs']} | {q['deep_ge20']} | {q['mid_5_20']} | {q['2_5']} | {q['lt2']} | "
                     f"{q.get('zero_contact', 0)} | {q['max_mm']:.1f} | {q['p50_mm']:.2f} / {q['p90_mm']:.2f} | "
                     f"{q['same']} / {q['cross']} |")
    lines.append("")

    # 2 visibility
    lines.append("## 2. P1+ 深穿可见性（射线第一命中）")
    lines.append("")
    lines.append("| 版本 | ≥线 对 | 可见 | 隐藏 | 可见比 | 簇 | 可见簇 / 隐藏簇 | ≥20mm 对 | ≥20mm 可见 | 最重可见簇 | 最重隐藏簇 |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for lab in labels:
        q = data[lab].get("si")
        if not q:
            lines.append(f"| {lab} | — | — | — | — | — | — | — | — | — | — |")
            continue
        v = (q.get("visibility") or {}).get("ge_line") or {}
        v20 = (q.get("visibility") or {}).get("ge20") or {}
        cl = data[lab].get("clusters") or []
        vis_c = [c for c in cl if c["visible"]]
        hid_c = [c for c in cl if not c["visible"]]
        top_v = max(vis_c, key=lambda c: c["depth_max_mm"]) if vis_c else None
        top_h = max(hid_c, key=lambda c: c["depth_max_mm"]) if hid_c else None

        def _c1(c):
            return "—" if c is None else f"{c['depth_max_mm']:.1f}mm（{c['pairs']}对，seen {c['seen_ratio']:.2f}）"
        lines.append(f"| {lab} | {v.get('pairs', 0)} | {v.get('visible', 0)} | {v.get('hidden', 0)} | "
                     f"{'' if v.get('visible_ratio') is None else format(v['visible_ratio'], '.1%')} | "
                     f"{len(cl)} | {len(vis_c)} / {len(hid_c)} | {v20.get('pairs', 0)} | {v20.get('visible', 0)} | "
                     f"{_c1(top_v)} | {_c1(top_h)} |")
    lines.append("")

    # 2b diff vs ref
    if diffs and ref in labels:
        lines.append(f"### 2b 与基准 **{ref}** 的空间差异（深穿面心最近邻匹配，容差 {diffs[ref].get('match_mm', 15.0):g}mm）")
        lines.append("")
        lines.append("| 版本 | 深穿面 | 基准深穿面 | 共有 | 候选新增 | 基准独有 | 新增 top 带 | 移除 top 带 | Δ对数 | Δ最深 mm |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|")
        for lab in labels:
            df = diffs.get(lab)
            if df is None or lab == ref:
                lines.append(f"| {lab} | — | — | — | — | — | — | — | — | — |")
                continue
            ab = sorted(df["added_bands"], key=lambda x: -x[1])[:2]
            rb = sorted(df["removed_bands"], key=lambda x: -x[1])[:2]
            at = "；".join(f"{b}（{c}）" for b, c in ab if c > 0) or "无"
            rt = "；".join(f"{b}（{c}）" for b, c in rb if c > 0) or "无"
            lines.append(f"| {lab} | {df['cand_deep']} | {df['ref_deep']} | {df['matched']} | {df['added']} | "
                         f"{df['removed']} | {at} | {rt} | "
                         f"{'—' if df['delta_pairs'] is None else format(df['delta_pairs'], '+d')} | "
                         f"{'—' if df['delta_max_mm'] is None else format(df['delta_max_mm'], '+.1f')} |")
        lines.append("")

    # 2c optional external crosscheck
    if xcheck:
        line = float(xcheck.get("line_mm", si0.get("cluster_line_mm", DEFAULT_CLUSTER_LINE_MM)))
        lines.append("### 2c 外部对拍（PyMeshLab 自相交面选择，机械对照；详见 `atlas_crosscheck.json`）")
        lines.append("")
        lines.append("外部工具只给「是否相交」（含贴面/零穿透），没有深度；看的是我方 ≥线深穿面的外部确认率与外部判交面的深度构成。")
        lines.append("")
        lines.append(f"| 版本 | 外部判交面（三角→多边形） | 我方 ≥{line:g}mm 面被确认 | recall(≥{line:g}mm) | recall(任意相交) | IoU(任意) | 判交→≥{line:g} / 0–{line:g} / =0 |")
        lines.append("|---|---|---|---|---|---|---|")
        for lab in labels:
            x = xcheck.get(lab)
            if not x:
                lines.append(f"| {lab} | — | — | — | — | — | — |")
                continue
            r5 = "—" if x["recall_ge_line"] is None else f"{x['recall_ge_line'] * 100:.1f}%"
            ra = "—" if x["recall_any"] is None else f"{x['recall_any'] * 100:.1f}%"
            lines.append(f"| {lab} | {x['n_ext_polys']}（{x['n_sel_tris']}→{x['n_mapped_tris']}） | "
                         f"{x['inter_ge_line']}/{x['n_ours_ge_line']} | {r5} | {ra} | {x['iou_any']} | "
                         f"{x['inter_ge_line']} / {x['ext_shallow']} / {x['ext_zero_depth']} |")
        lines.append("")

    # 3 topo
    lines.append("## 3. P2 布线拓扑（core.quadq，四边面）")
    lines.append("")
    lines.append("| 版本 | 判词 | 四边面 | 扭面(蝶形) | 翻面 sj<0 | 折面 >90° | 翘面 30–90° | sj_min | warp p95 |")
    lines.append("|---|---|---|---|---|---|---|---|---|")
    for lab in labels:
        q = data[lab].get("topo") or {}
        lines.append(f"| {lab} | {q.get('verdict', '—')} | {q.get('faces_quad', 0):,} | {q.get('bowtie', 0)} | "
                     f"{q.get('flipped', 0)} | {q.get('warp_gt90', 0)} | {q.get('warp_gt30', 0) - q.get('warp_gt90', 0)} | "
                     f"{'—' if q.get('sj_min') is None else format(q['sj_min'], '.2f')} | "
                     f"{'—' if q.get('warp_p95') is None else format(q['warp_p95'], '.1f') + '°'} |")
    lines.append("")

    # 4 structure + components
    lines.append("## 4. P0 结构硬裁（复用 g1_pick._structure）+ P3 连通件")
    lines.append("")
    lines.append("| 版本 | H1 身体整 | H2 脚独立 | H3 手↔身 | 裙独立 | body 件 | 足/膝/裙/胸主导件 | 指尖件 | 连通件 | 最大件% | top3% |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for lab in labels:
        d = data[lab]
        st = d.get("structure") or {}
        sh = d["comp_share"][d["comp_order"]]
        bc = st.get("band_comp") or {}
        band = "/".join("#%s" % bc.get(k) if bc.get(k) is not None else "—" for k in ("foot", "knee", "skirt", "chest"))
        lines.append(f"| {lab} | {_b(st.get('H1_body_whole'))} | {_b(st.get('H2_foot_loose'))} | "
                     f"{_b(st.get('H3_hand_on_body'))} | {_b(st.get('skirt_loose'))} | "
                     f"#{st.get('body_comp', '—')} | {band} | #{st.get('fingertip_comp', '—')} | "
                     f"{d['n_comp']} | {100 * sh[0]:.1f}% | {100 * sh[:3].sum():.1f}% |")
    lines.append("")
    lines.append("> 件号 = 图 3 随机着色里的连通件编号（最大件为灰）；H 判词与 `g1_pick.structure_of` 同源同判。")
    lines.append("")

    # 5 UV
    lines.append("## 5. G2 UV 岛密度（smart66 对照件）")
    lines.append("")
    if any(data[lab].get("uv") for lab in labels):
        lines.append("| 版本 | 总岛 | 热点壳岛数 | 热点壳面积占比 | 热点壳面占比 | 连通壳数 | 壳中位岛数 | 热点壳占全模型岛 |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for lab in labels:
            u = data[lab].get("uv")
            if not u:
                lines.append(f"| {lab} | — | — | — | — | — | — | — |")
                continue
            lines.append(f"| {lab} | {u['islands']:,} | {u['hot_islands']:,} | {100 * u['hot_area_share']:.1f}% | "
                         f"{100 * u['hot_face_share']:.1f}% | {u['shells']} | {u['median_shell_islands']:.0f} | "
                         f"{100 * u['hot_islands'] / max(1, u['islands']):.1f}% |")
    else:
        lines.append("（未提供 `--uv-dir`，跳过 UV 面板）")
    lines.append("")

    # 6 zone hotspots
    lines.append("## 6. 高度带热点（每版 top3，按面数）")
    lines.append("")
    for lab in labels:
        zs = data[lab].get("zones") or []
        if not zs:
            continue
        if data[lab].get("si"):
            deep = sorted([z for z in zs if (z.get("si_deep_polys") or 0) > 0],
                          key=lambda z: -z["si_deep_polys"])[:3]
            dtxt = "；".join(f"{z['band']}：{z['si_deep_polys']} 面（max {z['si_max_mm']:.1f}mm）" for z in deep) or "无"
        else:
            dtxt = "—（--no-si）"
        top = sorted([z for z in zs if (z.get("warp90") or 0) > 0], key=lambda z: -z["warp90"])[:3]
        ttxt = "；".join(f"{z['band']}：{z['warp90']} 面（扭 {z['bowtie']}）" for z in top) or "无"
        lines.append(f"- **{lab}** ｜ 深穿：{dtxt} ｜ 折/翻/扭：{ttxt}")
    lines.append("")

    # 7 clusters top
    lines.append("## 7. 最深深穿簇 Top5（每版）")
    lines.append("")
    lines.append("| 版本 | 簇 | 对数 | 最深 mm | 高度带(y_norm) | 位置带 | 可见面占比 | 判定 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    for lab in labels:
        cl = sorted(data[lab].get("clusters") or [], key=lambda c: -c["depth_max_mm"])[:5]
        if not cl:
            lines.append(f"| {lab} | — | — | — | — | — | — | — |")
            continue
        for c in cl:
            lines.append(f"| {lab} | {c['cid']} | {c['pairs']} | {c['depth_max_mm']:.2f} | "
                         f"{c['y_norm'][0]:.2f}–{c['y_norm'][1]:.2f} | {c['band']} | {c['seen_ratio']:.2f} | "
                         f"{'可见' if c['visible'] else '隐藏'} |")
    lines.append("")

    # 8 图索引
    lines.append("## 8. 图索引")
    lines.append("")
    lines.append("| 文件 | 内容 |")
    lines.append("|---|---|")
    lines.append("| `atlas_00_overview.png` | 四维总览（每行一维度 × 每列一版本，front 缩略） |")
    lines.append("| `atlas_01_self_intersect_depth.png` | 逐多边形 max 穿透深度热图（front/back） |")
    lines.append("| `atlas_01b_self_intersect_zoom.png` | 深穿嫌疑带同尺度放大 |")
    lines.append("| `atlas_02_topology_defects.png` | 逐面拓扑缺陷类别（warp / 翻面 / 扭面） |")
    lines.append("| `atlas_03_components.png` | 连通件随机着色 + 四条硬裁高度带与主导件号 |")
    lines.append("| `atlas_04_uv_hotspot.png` | 逐面 UV 岛密度（按所属壳的岛数，log 色标） |")
    lines.append("| `atlas_05_deep_clusters_visibility.png` | 深穿簇落点 × 可见性（红圈外露 / 蓝叉隐藏） |")
    lines.append("| `atlas_06_zone_matrix.png` | 高度带 × 版本缺陷载荷矩阵 |")
    lines.append("| `atlas_07_diff_vs_ref.png` | 各版相对基准版的深穿面空间差异（红圈新增 / 蓝叉移除 / 紫点共有） |")
    lines.append("")
    lines.append("### 8.1 面索引清单 `atlas_faces.json`")
    lines.append("")
    lines.append("每版给出 `deep_ge_line`（≥线深穿多边形 `[poly, depth_mm]`，按深度降序）、`deep_ge20` 子集、"
                 "`visible_deep`（可见深穿子集，清理优先）与簇清单（含 `y_norm`/`seen_ratio`、簇级 `polys`/`visible_polys`）；"
                 "`poly` 为输入 OBJ 面顺序的 0-based 索引，可直接在 Blender 等处按面索引选中复核。")
    lines.append("")
    lines.append("| 版本 | 多边形数 | ≥线深穿面 | ≥20mm 面 | 深穿簇 |")
    lines.append("|---|---|---|---|---|")
    for lab in labels:
        pd = data[lab].get("poly_depth")
        if pd is None:
            lines.append(f"| {lab} | {len(data[lab]['F'])} | — | — | — |")
            continue
        n5 = int((pd >= float(si0.get("cluster_line_mm", DEFAULT_CLUSTER_LINE_MM))).sum())
        n20 = int((pd >= 20.0).sum())
        lines.append(f"| {lab} | {len(data[lab]['F'])} | {n5} | {n20} | {len(data[lab].get('clusters') or [])} |")
    lines.append("")
    lines.append("## 9. 限制")
    lines.append("")
    lines.append("- 正交投影为按面心深度排序的画家算法（近似遮挡），细部目检仍需回渲染特写。")
    lines.append("- 可见性判的是相交三角面是否外露，不是穿透点本身；改 `--dirs` 后不可与旧读数横比。")
    lines.append("- 深度是法向穿透深度，不是 SDF 真深度。")
    lines.append("")
    dst = os.path.join(out, "atlas_report.md")
    atomic_write_text(dst, "\n".join(lines))
    return dst


def _sig(path):
    st = os.stat(path)
    return [os.path.abspath(path), int(st.st_size), int(st.st_mtime_ns)]


def summary_of(d):
    keep = ("label", "path", "n_comp", "topo", "uv", "si", "clusters", "uv_error", "structure", "zones")
    out = {k: d.get(k) for k in keep}
    out["comp_share_top5"] = [float(x) for x in d["comp_share"][d["comp_order"][:5]]]
    return out


def run(models, labels, out, *, uv_dir=None, uv_suffix="_smart66", reuse=False, with_si=True,
        cluster_line_mm=DEFAULT_CLUSTER_LINE_MM, radius_mm=DEFAULT_RADIUS_MM, dirs_n=DEFAULT_DIRS,
        eps=DEFAULT_EPS, cache_dir=None, title="", ref=None, match_mm=15.0, xcheck="off"):
    os.makedirs(out, exist_ok=True)
    cache_dir = cache_dir or os.path.join(out, "_cache")
    os.makedirs(cache_dir, exist_ok=True)
    data = {}
    for path, lab in zip(models, labels):
        uv_path = os.path.join(uv_dir, f"{os.path.splitext(os.path.basename(path))[0]}{uv_suffix}.obj") if uv_dir else None
        cp = os.path.join(cache_dir, f"{lab}.pkl")
        sig = {"models": _sig(path), "uv": _sig(uv_path) if uv_path and os.path.isfile(uv_path) else None,
               "args": [with_si, float(cluster_line_mm), float(radius_mm), int(dirs_n), float(eps), REV]}
        if reuse and os.path.exists(cp):
            try:
                with open(cp, "rb") as fh:
                    cached = pickle.load(fh)
                if cached.get("sig") == sig:
                    data[lab] = cached["data"]
                    continue
            except Exception as ex:  # noqa: BLE001
                print(f"selection_atlas: 缓存不可用，重算 {lab}（{type(ex).__name__}）", file=sys.stderr)
        t0 = time.time()
        d = analyze_model(path, lab, uv_path=uv_path, with_si=with_si, cluster_line_mm=cluster_line_mm,
                          radius_mm=radius_mm, dirs_n=dirs_n, eps=eps)
        d["sec"] = round(time.time() - t0, 1)
        from proc_io import atomic_write_bytes
        atomic_write_bytes(cp, pickle.dumps({"sig": sig, "data": d}))
        data[lab] = d
    summary = {lab: summary_of(data[lab]) for lab in labels}
    from proc_io import write_json
    write_json(os.path.join(out, "atlas_summary.json"), summary, indent=1)
    ref = ref if ref in labels else labels[0]
    diffs = {}
    if with_si:
        for lab in labels:
            diffs[lab] = spatial_diff(data[ref], data[lab], line_mm=cluster_line_mm, match_mm=match_mm) if lab != ref else None
        # 基准自身也给一份用于统一取值（line/mm 参数；counts 取自身）
        dd = spatial_diff(data[ref], data[ref], line_mm=cluster_line_mm, match_mm=match_mm)
        if dd is not None:
            dd["removed"] = 0
            dd["added"] = 0
            dd["added_bands"] = [[b, 0] for b, _c in dd["added_bands"]]
            dd["removed_bands"] = [[b, 0] for b, _c in dd["removed_bands"]]
        diffs[ref] = dd
    ranking = rank_models(data, labels, line_mm=cluster_line_mm)
    ranking["recommendation"] = recommend_model(data, labels, ranking=ranking, line_mm=cluster_line_mm)
    write_json(os.path.join(out, "atlas_ranking.json"), ranking, indent=1)
    write_faces_index(data, labels, out, line_mm=cluster_line_mm)
    failed = []
    xcheck_res = None
    if xcheck == "pml":
        try:
            xcheck_res = crosscheck_pml(models, labels, data, line_mm=cluster_line_mm)
            write_json(os.path.join(out, "atlas_crosscheck.json"), xcheck_res, indent=1)
        except Exception as ex:  # noqa: BLE001
            failed.append(f"atlas_crosscheck.json: {type(ex).__name__}: {ex}")
    try:
        write_report(data, labels, out, title, diffs=(diffs or None), ref=ref, ranking=ranking, xcheck=xcheck_res)
    except Exception as ex:  # noqa: BLE001
        print(f"selection_atlas: atlas_report.md 生成失败（{type(ex).__name__}: {ex}）", file=sys.stderr)

    # 出图（任一幅失败不拖垮其它幅；返回失败列表）
    jobs = [("atlas_01_self_intersect_depth.png", lambda p: fig_si(data, labels, p, title), with_si),
            ("atlas_01b_self_intersect_zoom.png", lambda p: fig_si_zoom(data, labels, p, title=title), with_si),
            ("atlas_02_topology_defects.png", lambda p: fig_topo(data, labels, p, title), True),
            ("atlas_03_components.png", lambda p: fig_components(data, labels, p, title), True),
            ("atlas_06_zone_matrix.png", lambda p: fig_zone_matrix(data, labels, p, title), True)]
    for name, fn, cond in jobs:
        if not cond:
            continue
        try:
            fn(os.path.join(out, name))
        except Exception as ex:  # noqa: BLE001
            failed.append(f"{name}: {type(ex).__name__}: {ex}")
    if with_si:
        try:
            fig_cluster_visibility(data, labels, os.path.join(out, "atlas_05_deep_clusters_visibility.png"), title)
        except Exception as ex:  # noqa: BLE001
            failed.append(f"atlas_05_deep_clusters_visibility.png: {type(ex).__name__}: {ex}")
        try:
            fig_diff(data, labels, os.path.join(out, "atlas_07_diff_vs_ref.png"), diffs, ref, title)
        except Exception as ex:  # noqa: BLE001
            failed.append(f"atlas_07_diff_vs_ref.png: {type(ex).__name__}: {ex}")
    try:
        fig_uv(data, labels, os.path.join(out, "atlas_04_uv_hotspot.png"), title)
    except Exception as ex:  # noqa: BLE001
        failed.append(f"atlas_04_uv_hotspot.png: {type(ex).__name__}: {ex}")
    try:
        thumbs = os.path.join(out, "_thumbs")
        make_thumbs(data, labels, thumbs)
        fig_overview(data, labels, os.path.join(out, "atlas_00_overview.png"), thumbs, title)
    except Exception as ex:  # noqa: BLE001
        failed.append(f"atlas_00_overview.png: {type(ex).__name__}: {ex}")
    return data, summary, failed


def _render_line(lab, d):
    s = d.get("si") or {}
    u = d.get("uv") or {}
    t = d.get("topo") or {}
    v = (s.get("visibility") or {}).get("ge_line") or {}
    parts = [f"[{lab}] {d.get('sec', '?')}s"]
    if s:
        parts.append(f"SI {s['pairs']} 对（≥20 {s['deep_ge20']} · max {s['max_mm']:.1f}mm）"
                     f"｜≥{s.get('cluster_line_mm', 5):.0f}mm 可见 {v.get('visible', 0)}/{v.get('pairs', 0)}"
                     f"｜簇 {s.get('clusters_n', 0)}")
    parts.append(f"topo 扭{t.get('bowtie', 0)} 翻{t.get('flipped', 0)} 折{t.get('warp_gt90', 0)}")
    st = d.get("structure") or {}
    if st:
        hflags = ("H1_body_whole", "H2_foot_loose", "H3_hand_on_body", "skirt_loose")
        parts.append("H1%s H2%s H3%s 裙%s" % tuple("√" if st.get(k) else "×" for k in hflags))
    parts.append(f"件 {d['n_comp']} 最大 {100*d['comp_share'].max():.1f}%")
    if u:
        parts.append(f"UV 岛 {u['islands']} 热点壳 {u['hot_islands']}")
    return " | ".join(parts)


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="selection_atlas.py", description="多版白模选版冲突维度空间定位图集（只读诊断）")
    ap.add_argument("models", nargs="+", help="待比较的白模 OBJ（≥2 版；焊后件/生成源原件均可，须保留多边形面）")
    ap.add_argument("--out", required=True, help="输出目录（图 + atlas_summary.json + _cache/）")
    ap.add_argument("--labels", default="", help="版本短标签，逗号分隔，缺省用文件名 stem")
    ap.add_argument("--uv-dir", default="", help="smart66 对照件目录（<stem>_smart66.obj）；缺省跳过 UV 面板")
    ap.add_argument("--uv-suffix", default="_smart66", help="UV 对照件文件名后缀（默认 _smart66）")
    ap.add_argument("--reuse", action="store_true", help="签名（路径/大小/mtime/参数）未变则复用缓存，只重绘")
    ap.add_argument("--no-si", action="store_true", help="跳过自穿模（大网格快速出拓扑/连通件/UV）")
    ap.add_argument("--cluster-line-mm", type=float, default=DEFAULT_CLUSTER_LINE_MM)
    ap.add_argument("--radius-mm", type=float, default=DEFAULT_RADIUS_MM)
    ap.add_argument("--dirs", type=int, default=DEFAULT_DIRS)
    ap.add_argument("--eps", type=float, default=DEFAULT_EPS)
    ap.add_argument("--json", default="", help="额外输出汇总 JSON 路径（缺省只写 OUT/atlas_summary.json）")
    ap.add_argument("--title", default="", help="资产/批次名，写进每张图标题与 atlas_report.md（缺省不前缀）")
    ap.add_argument("--ref", default="", help="空间差异对照的基准版标签（缺省第一个 label）；影响 atlas_07 与报告 2b")
    ap.add_argument("--match-mm", type=float, default=15.0, help="跨版深穿面心最近邻匹配容差 mm（默认 15）")
    ap.add_argument("--xcheck", choices=("off", "pml"), default="off",
                    help="可选外部对拍：pml=用 PyMeshLab 自相交面选择核验（需已装 pymeshlab；写 atlas_crosscheck.json 与报告 2c）")
    a = ap.parse_args(argv)

    models = [os.path.abspath(m) for m in a.models]
    missing = [m for m in models if not os.path.isfile(m)]
    if len(models) < 2 or missing:
        if missing:
            print("selection_atlas: 找不到 %s" % ", ".join(missing))
        else:
            print(__doc__.strip().splitlines()[0])
            print("用法：python _rigcheck/diagnostics/experiment/selection_atlas.py <v1.obj> <v2.obj> [...] --out OUTDIR")
        return 2
    labels = [x.strip() for x in a.labels.split(",") if x.strip()] if a.labels else \
             [os.path.splitext(os.path.basename(m))[0] for m in models]
    if len(labels) != len(models) or len(set(labels)) != len(labels):
        print("selection_atlas: --labels 必须与 models 一一对应且不重复")
        return 2
    if a.ref and a.ref not in labels:
        print("selection_atlas: --ref %s 不在 labels（%s）里" % (a.ref, ",".join(labels)))
        return 2
    data, summary, failed = run(models, labels, os.path.abspath(a.out), uv_dir=(os.path.abspath(a.uv_dir) if a.uv_dir else None),
                                uv_suffix=a.uv_suffix, reuse=a.reuse, with_si=not a.no_si,
                                cluster_line_mm=a.cluster_line_mm, radius_mm=a.radius_mm,
                                dirs_n=a.dirs, eps=a.eps, title=a.title,
                                ref=(a.ref or None), match_mm=a.match_mm, xcheck=a.xcheck)
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)) or ".", exist_ok=True)
        from proc_io import write_json
        write_json(a.json, {lab: summary_of(data[lab]) for lab in labels}, indent=1)
    for lab in labels:
        print(_render_line(lab, data[lab]))
    for c in (data[labels[0]].get("clusters") or [])[:5]:
        print("  簇 %s 对%d 最深%.1fmm %s seen(%.2f=%s)" % (
            c["cid"], c["pairs"], c["depth_max_mm"], c["band"], c["seen_ratio"],
            "可见" if c["visible"] else "隐藏"))
    xc_p = os.path.join(os.path.abspath(a.out), "atlas_crosscheck.json")
    if a.xcheck != "off" and os.path.isfile(xc_p):
        try:
            import json
            with open(xc_p, encoding="utf-8") as fh:
                xc = json.load(fh)
            parts = [f"{lab}: recall≥线 {x['recall_ge_line'] if x and x['recall_ge_line'] is not None else '—'}"
                     for lab, x in xc.items() if isinstance(x, dict)]
            print("外部对拍（PyMeshLab）: " + " | ".join(parts))
        except Exception as ex:  # noqa: BLE001
            print(f"selection_atlas: 对拍摘要读取失败（{type(ex).__name__}）", file=sys.stderr)
    print("图 → %s" % os.path.abspath(a.out))
    if failed:
        print("以下图幅失败（不静默）：")
        for f in failed:
            print("  ×", f)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
