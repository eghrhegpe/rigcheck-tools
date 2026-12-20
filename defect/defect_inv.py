#!/usr/bin/env python3
"""defect_inv.py — 网格缺陷账（按「看得见/印得出」两轴给判词，不按内部百分位）。

为什么存在（2026-12-08）：g1gate 的判词在 14 件交付 GLB 上全是 PASS_WITH_LIMITS——
触发它的是「有骨架」和「UV 岛 >200」这种结构项，不是缺陷。同一批件里 1 万对自交、
47 条翻转边、0 件水密，判词一个样。判词没有区分力，等于没判。

这里改用外部可引用的**绝对判据**（不是自建分位）：
  · 水密 / 流形 / 绕向：3MF Core Spec v1.3（MUST）、Autodesk Netfabb 工具链要求、
    X3D Printability 文档（任一 boundary edge 即 fail、非流形 >0 即 warn、绕向不一致即 warn）
  · 自交：3MF 是 SHOULD（"minimal self-intersections"），Autodesk 明确要求无自交；
    这里按**穿出深度**分档——≥0.5mm 引擎里看得见、≥2mm 是肉眼级插穿
  · 壁厚：FDM 1.2mm / SLA 0.4mm 起（Formlabs、Xometry、P3DA 公开规格）；本库资产按 0.4mm 报
两轴判词：
  render  = 翻转边 0 且 同件穿出 ≥2mm 自交 0      → 引擎里不会出肉眼级插穿
            （0.5–2mm 只报 major 不判负：薄纱/发丝层叠常有 1mm 级擦过）
  print   = 水密 且 非流形 0 且 翻转 0 且 退化 0    → 切片器能无歧义切片（X3D 口径）
壁厚与自交深度只报数，不折算成单一分数——分档比分数好复核。

用法：
    python3 defect_inv.py <mesh> [--json out.json]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import argparse
import json
import os
import sys
import time

import numpy as np

from proc_io import write_json  # noqa: E402
from core import mesh_selfint_peek as SI  # noqa: E402

THIN_P5_MM = 0.4          # 树脂/SLA 结构壁下限；FDM 需 1.2mm，读者自行上调
VISIBLE_MM = 0.5          # 引擎里开始看得见的穿出深度（与 selfint_peek 分档同一口径）
OBVIOUS_MM = 2.0


def _load(path):
    import trimesh
    m = trimesh.load(path, force="mesh", process=False)
    if isinstance(m, trimesh.Scene):
        m = trimesh.util.concatenate([g for g in m.geometry.values()])
    m.merge_vertices()
    return m


def _topology(m):
    """边账：边界 / 非流形 / 绕向不一致 / 退化面 / 壳数。口径同 geomqa（焊后）。"""
    e = m.edges_unique
    cnt = np.bincount(m.edges_unique_inverse)
    tri = m.faces
    he = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
    a = np.minimum(he[:, 0], he[:, 1]); b = np.maximum(he[:, 0], he[:, 1])
    key = a.astype(np.int64) * (len(m.vertices) + 1) + b
    order = np.argsort(key, kind="stable")
    key_s = key[order]
    flip_s = (he[:, 0] > he[:, 1])[order]
    same = key_s[1:] == key_s[:-1]
    # 每条无向边出现几次（按排序后的半边顺序展开），只把恰好成对的边算绕向
    uk, counts = np.unique(key_s, return_counts=True)
    count_per_he = np.repeat(counts, counts)
    pair_same = same & (count_per_he[:-1] == 2) & (~flip_s[:-1]) & (~flip_s[1:])
    area = m.area_faces
    med = float(np.median(area)) if len(area) else 0.0
    degenerate = int((area < max(med * 1e-8, 1e-14)).sum())
    return dict(
        boundary_edges=int((cnt == 1).sum()),
        nonmanifold_edges=int((cnt > 2).sum()),
        flip_edges=int(pair_same.sum()),
        degenerate_faces=degenerate,
        shells=_shell_count(m),
        watertight=bool(m.is_watertight),
        euler=int(m.euler_number),
    )


def _fragmentation(m):
    """碎片化：每壳面数中位 / 大壳占比。混元直出实测 60k 面切成 1,437 壳、每壳中位 8 面——
    这种「泡沫」几乎不可能自交，于是自交指标天然漂亮，但它没有连续曲面可用。
    把碎片化单列一轴，防止用碎片躲过自交判词。
    """
    if not len(m.faces):
        return dict(shells=0, median_faces_per_shell=0, max_shell_faces=0)
    import trimesh
    lab = trimesh.graph.connected_component_labels(m.face_adjacency, node_count=len(m.faces))
    sz = np.bincount(lab)
    return dict(shells=int(len(sz)), median_faces_per_shell=int(np.median(sz)),
                max_shell_faces=int(sz.max()), p10_faces_per_shell=int(np.percentile(sz, 10)))


def _shell_count(m):
    """壳数：按面邻接做连通分量。不用 `m.split()`——它在本库的开放网格上会把进程打死。"""
    if not len(m.faces):
        return 0
    import trimesh
    lab = trimesh.graph.connected_component_labels(m.face_adjacency, node_count=len(m.faces))
    return int(lab.max()) + 1


def _thickness(m, n=300, seed=0):
    if len(m.faces) < 50:
        return dict(samples=0, note="too small")
    rng = np.random.default_rng(seed)
    idx = rng.choice(len(m.faces), min(n, len(m.faces)), replace=False)
    cen = m.triangles[idx].mean(axis=1)
    nrm = m.face_normals[idx]
    o = cen - nrm * 1e-4
    try:
        loc, ridx, _ = m.ray.intersects_location(o, -nrm, multiple_hits=False)
    except Exception as ex:                      # ray 引擎缺 rtree 等
        return dict(samples=0, note=f"ray-fail:{ex}")
    dist = np.linalg.norm(loc - o[ridx], axis=1) if len(loc) else np.array([])
    if not len(dist):
        return dict(samples=int(len(idx)), hits=0)
    return dict(samples=int(len(idx)), hits=int(len(dist)),
                med_mm=round(float(np.median(dist)) * 1000, 2),
                p5_mm=round(float(np.percentile(dist, 5)) * 1000, 2),
                min_mm=round(float(dist.min()) * 1000, 2),
                thin_pct=round(float((dist < THIN_P5_MM / 1000).mean()) * 100, 1))


def measure(path, selfint=True):
    t0 = time.time()
    m = _load(path)
    topo = _topology(m)
    out = dict(file=path, verts=int(len(m.vertices)), faces=int(len(m.faces)))
    out["topology"] = topo
    out["fragmentation"] = _fragmentation(m)
    out["thickness"] = _thickness(m)
    height = float(m.extents.max()) if len(m.faces) else 0.0   # 身高=最长边，不是固定 z 轴
    out["units"] = dict(height=round(height, 4) if height else None,
                        note="网格未声明单位；本库资产高度≈1.0（按身高归一，取最长边），mm 字段只是 unit×1000")
    # 先放掉 trimesh 网格再跑自交：1.49M 面件两套数组同时在场会顶爆 7GB（2026-12-08 实测被 kill）
    import gc
    del m
    gc.collect()
    if selfint:
        si = SI.run(path, fast=True)
        if "error" in si:
            out["selfint"] = {"error": si["error"]}
        else:
            out["selfint"] = {k: si.get(k) for k in (
                "selfint_pairs", "depth_ge_0p5mm", "depth_ge_2mm", "depth_ge_10mm",
                "depth_max_mm", "angle_median_deg", "same_part", "cross_part",
                "same_dep_ge_0p5mm", "same_dep_ge_2mm", "cross_dep_ge_0p5mm",
                "candidate_pairs", "truncated_tris")}
            h = height if height > 1e-9 else 0.0
            dm = si.get("depth_max_mm") or 0.0
            si["depth_max_pct_height"] = round((dm / 1000.0) / h * 100, 2) if h else None
            out["selfint"] = si
            si["worst_parts"] = si.get("worst_parts", [])[:5]
    # 两轴判词（绝对判据，无统计阈值）
    t = topo
    si_ = out.get("selfint", {})
    render_ok = t["flip_edges"] == 0 and int(si_.get("same_dep_ge_2mm") or 0) == 0
    print_ok = (t["watertight"] and t["nonmanifold_edges"] == 0
                and t["flip_edges"] == 0 and t["degenerate_faces"] == 0)
    # 连续性：壳内面数中位 <20 就是碎片泡沫（混元直出实测 8–10 面/壳），无论自交多低都不可用
    frag = out["fragmentation"]
    # 件太小（<2k 面）时碎片阈值不适用：一个 box 12 面、每壳 6 面并不代表泡沫
    continuity_ok = frag["median_faces_per_shell"] >= 20 or out["faces"] < 2000
    thin = out["thickness"].get("p5_mm")
    issues = []
    if not t["watertight"]:
        issues.append({"issue": "open_shell", "severity": "info" if render_ok else "major",
                       "detail": f"边界边 {t['boundary_edges']:,}，焊后 {t['shells']} 壳；渲染不受影响，切片器会填错"})
    if t["flip_edges"]:
        issues.append({"issue": "winding", "severity": "major",
                       "detail": f"{t['flip_edges']} 条边两半边同向 → 法线不一致，背面/光照会花"})
    if t["nonmanifold_edges"]:
        issues.append({"issue": "nonmanifold", "severity": "minor",
                       "detail": f"{t['nonmanifold_edges']} 条边 >2 面"})
    if t["degenerate_faces"]:
        issues.append({"issue": "degenerate", "severity": "minor",
                       "detail": f"{t['degenerate_faces']} 个零面积三角"})
    si = out.get("selfint", {})
    # 判词只认同件自交：跨件相交是「衣层/发束叠着」，分层资产里是常态，报出来但不判负
    if si.get("same_dep_ge_2mm"):
        issues.append({"issue": "selfint_same_obvious", "severity": "critical",
                       "detail": f"同件内 {si['same_dep_ge_2mm']} 对穿出 ≥2mm（肉眼级插穿），最深 {si.get('depth_max_mm')}mm"})
    if (si.get("same_dep_ge_0p5mm") or 0) - (si.get("same_dep_ge_2mm") or 0) > 0:
        issues.append({"issue": "selfint_same_visible", "severity": "info",
                       "detail": f"同件内 {(si['same_dep_ge_0p5mm'] - (si.get('same_dep_ge_2mm') or 0))} 对穿出 0.5–2mm"})
    if si.get("cross_dep_ge_0p5mm"):
        issues.append({"issue": "layering_cross_part", "severity": "info",
                       "detail": f"跨件 {si['cross_dep_ge_0p5mm']} 对穿出 ≥0.5mm（衣层/发束层叠，分层资产常态）"})
    if not continuity_ok:
        issues.append({"issue": "fragmented", "severity": "critical",
                       "detail": f"{frag['shells']} 壳、每壳面数中位 {frag['median_faces_per_shell']}"
                                 f"（<20 = 片段泡沫：自交低是因为没连续曲面可交）"})
    if thin is not None and thin < THIN_P5_MM:
        issues.append({"issue": "thin_wall", "severity": "info",
                       "detail": f"壁厚 P5 {thin}mm < {THIN_P5_MM}mm（FDM 需 1.2mm）"})
    out.update(verdict={"render": "PASS" if render_ok else "FAIL",
                        "print": "PASS" if print_ok else "FAIL",
                        "continuity": "PASS" if continuity_ok else "FAIL",
                        "basis": "3MF Core Spec §mesh / X3D printability / Autodesk Netfabb；自交按穿出深度分档"},
               issues=issues, sec=round(time.time() - t0, 1))
    return out


def render(r):
    if "error" in r:
        return f"{os.path.basename(r.get('file', '?'))}: {r['error']}"
    t = r["topology"]
    si = r.get("selfint", {})
    th = r.get("thickness", {})
    head = (f"{os.path.basename(r['file'])}：三角 {r['faces']:,} / 焊后 {t['shells']} 壳 | "
            f"render={r['verdict']['render']} print={r['verdict']['print']} "
            f"continuity={r['verdict']['continuity']}")
    lines = [head,
             f"  水密={t['watertight']} 边界边={t['boundary_edges']:,} 非流形={t['nonmanifold_edges']} "
             f"翻转={t['flip_edges']} 退化={t['degenerate_faces']}",
             f"  自交 {si.get('selfint_pairs', '?')} 对（同件≥0.5mm {si.get('same_dep_ge_0p5mm', '?')} / "
             f"跨件≥0.5mm {si.get('cross_dep_ge_0p5mm', '?')}，最深 {si.get('depth_max_pct_height', '?')}% 身高）",
             f"  壁厚 中位 {th.get('med_mm', '?')}mm / P5 {th.get('p5_mm', '?')}mm / 最小 {th.get('min_mm', '?')}mm",
             f"  碎片化 {r['fragmentation']['shells']} 壳 / 每壳中位 {r['fragmentation']['median_faces_per_shell']} 面"]
    for it in r["issues"]:
        lines.append(f"  [{it['severity']}] {it['issue']}: {it['detail']}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("mesh")
    ap.add_argument("--json", default="")
    ap.add_argument("--no-selfint", action="store_true")
    a = ap.parse_args(argv)
    r = measure(a.mesh, selfint=not a.no_selfint)
    print(render(r))
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        write_json(a.json, r, indent=1)
        print(f"json → {a.json}")
    return 0 if r["verdict"]["render"] == "PASS" else 1


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main))
