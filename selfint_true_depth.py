#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfint_true_depth.py — 自交对「真穿透深度」重测（只读，纯 Python）

## 为什么有这一件

`self_intersect` 的 `depth` 是「顶点到对面三角所在平面的有符号距离」双向取绝对值最大
（= max(pen, out)）：它把「扎进对方体内」(pen) 与「从对方平面向外凸出」(out) 混在一个数里，
又受粗三角面的平面放大。2026-12-16 特莉波卡白模实测：旧口径 892 对跨件 >5 mm 里
真穿透（顶点在对方壳内、到壳面最近距离）>5 mm 的只有 409 对——袜口 142 个顶点只有 2 个
真陷进腿面。本工具把「顶点到对面三角平面」换成「顶点到对方壳面的最近距离 + 绕数判内外」，
并保留旧口径逐对对照。

## 口径（与 `.work` 探针逐位对齐，已升格为工具）

- 候选对 = `self_intersect` 证据里跨件且旧口径 depth_mm > `--line-mm`（默认 5 mm）的对；
  加 `--include-same` 也收同件自卷对。
- 每个候选面取顶点（默认 6 个：两面各 3 顶点）对「对方所属件」的壳面测最近距离；
  `--samples full` 追加每面的面心与三条边中点（每面 7 个采样点）。
- 内外：默认 `winding`（广义绕数 w > 0.5，对非水密壳平滑）；同时输出 `parity`（射线奇偶）
  与法线符号两列对照。`true_depth_mm` 默认 = 绕数口径；`--inside parity` 可切主口径。
- 壳面 = 与顶点所属件不同的「对方件」全部三角（`vertex_comp` 连通件号，多数票归属）。
- 零 = 没有采样点在对方壳内（只是擦过）；不是「测不了」。
- 模型单位按米：obj 坐标 ×1000 = mm（与 si_split / s3gate 同口径）。

## 用法

    python _rigcheck/selfint_true_depth.py <x.obj> --outdir OUT [--line-mm 5]
        [--thresholds 5,13] [--samples vertices|full] [--inside winding|parity]
        [--include-same] [--audit] [--si-json pre.json] [--max-pairs N]

输出到 `--outdir`（默认 `<obj 同目录>/selfint_true_depth/`）：
    true_depth_pairs.csv    每对一行（新旧口径 + pen/out + 绕数/奇偶/法线）
    true_depth_vertices.csv 每个采样点一行（距离/绕数/奇偶/法线）
    true_depth_summary.json 计数、阈值线、审计（--audit）、指纹（src_sha16 + rev）
"""
from __future__ import annotations

import collections
import csv
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)
_PARTS = os.path.join(_HERE, "part")
if _PARTS not in sys.path:
    sys.path.insert(0, _PARTS)

import numpy as np

from core import si_geom

TOOL = "selfint_true_depth"
REV = 1
DEFAULT_LINE_MM = 5.0
DEFAULT_THRESHOLDS = (5.0, 13.0)


def parse_kv_argv(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pos, kv = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            else:
                v = "1"
            kv[k.replace("-", "_")] = v
        else:
            pos.append(a)
        i += 1
    return pos, kv


def _sha16(path):
    try:
        from rigcheck_util import sha256_of
        return sha256_of(path, short=16)
    except ImportError:
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()[:16]


def _samples_of_tri(tri_pts, mode):
    """一个三角的采样点：顶点（3）或顶点+面心+边中点（7）。返回 [(tag, point)]。"""
    out = [("v%d" % k, tri_pts[k]) for k in range(3)]
    if mode == "full":
        out.append(("centroid", tri_pts.mean(axis=0)))
        for k in range(3):
            out.append(("m%d%d" % (k, (k + 1) % 3), 0.5 * (tri_pts[k] + tri_pts[(k + 1) % 3])))
    return out


def measure_pairs(V, tris, tri_part, pairs, *, samples="vertices", inside_mode="winding",
                  chunk=12, progress=None):
    """对候选对列表测真深度。

    pairs: list[dict(face_a, face_b, part_a, part_b, old_depth_mm, ...)]
    返回 (rows, vertex_rows, diag)。rows 每对一行；vertex_rows 每采样点一行。
    """
    shells = {p: tris[tri_part == p] for p in sorted(set(tri_part.tolist())) if p >= 0}
    # 查询缓存：顶点（同一顶点对同一目标壳只需测一次）
    cache = {}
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
        for side, face, target in (("a", fa, pb), ("b", fb, pa)):
            if target not in shells:
                continue
            T = shells[target]
            tpts = V[tris[face]]
            for tag, pt in _samples_of_tri(tpts, samples):
                if tag.startswith("v"):
                    vi = int(tris[face][int(tag[1:])])
                    key = (vi, target)
                    if key in cache:
                        d_m, w, inr, inn = cache[key]
                    else:
                        d, j, q, n = si_geom.closest_dists(pt[None, :], V, T, chunk=1)
                        w = float(si_geom.winding_numbers(pt[None, :], V, T)[0])
                        inr = bool(si_geom.ray_parity_inside(pt[None, :], V, T)[0])
                        inn = bool(((pt - q[0]) * n[0]).sum() < 0)
                        d_m = float(d[0])
                        cache[key] = (d_m, w, inr, inn)
                    vid = vi
                else:
                    d, j, q, n = si_geom.closest_dists(pt[None, :], V, T, chunk=1)
                    w = float(si_geom.winding_numbers(pt[None, :], V, T)[0])
                    inr = bool(si_geom.ray_parity_inside(pt[None, :], V, T)[0])
                    inn = bool(((pt - q[0]) * n[0]).sum() < 0)
                    d_m = float(d[0])
                    vid = ""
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


def analyze(obj, *, outdir=None, line_mm=DEFAULT_LINE_MM, thresholds=DEFAULT_THRESHOLDS,
            samples="vertices", inside_mode="winding", include_same=False, audit=False,
            si_json=None, max_pairs=None, write=True, progress=None):
    import self_intersect as SI
    import part_peek

    if samples not in ("vertices", "full"):
        raise ValueError("samples 只认 vertices / full")
    if inside_mode not in ("winding", "parity"):
        raise ValueError("inside_mode 只认 winding / parity")
    if si_json:
        with open(si_json, encoding="utf-8") as f:
            si = json.load(f)
    else:
        si = SI.check_file(str(obj), max_candidates=None, max_report=10 ** 9)
    V, faces, tris, t2p = si_geom.load_obj_tris(obj)
    if len(tris) != int(si.get("triangles", -1)):
        raise SystemExit("selfint_true_depth: 三角数对不上（%d vs %s）——三角化顺序变了，先修口径"
                         % (len(tris), si.get("triangles")))
    pk = part_peek.analyze(str(obj), vertex_maps=True, with_bowtie=False)
    vc = np.asarray(pk["vertex_comp"], dtype=np.int64)
    tri_part = si_geom.tri_part_ids(tris, vc, n_verts=len(V))
    diag_mm = float(si.get("diag", 0.0)) * 1000.0

    pairs = []
    for e in si.get("evidence") or []:
        if e.get("face_b") is None or e.get("depth_rel") is None:
            continue
        dmm = float(e["depth_rel"]) * diag_mm
        if dmm <= line_mm:
            continue
        fa, fb = int(e["face_a"]), int(e["face_b"])
        pa, pb = int(tri_part[fa]), int(tri_part[fb])
        if pa < 0 or pb < 0:
            continue
        if (not include_same) and pa == pb:
            continue
        pos = e.get("position")
        pairs.append(dict(face_a=fa, face_b=fb, part_a=pa, part_b=pb,
                          old_depth_mm=dmm,
                          pen_depth_mm=float(e.get("pen_depth") or 0.0) * 1000.0,
                          out_depth_mm=float(e.get("out_depth") or 0.0) * 1000.0,
                          position_mm=[1000.0 * float(x) for x in pos] if pos else None))
    if max_pairs:
        pairs = pairs[:int(max_pairs)]
    if not pairs:
        rows, vrows = [], []
    else:
        rows, vrows = measure_pairs(V, tris, tri_part, pairs, samples=samples,
                                    inside_mode=inside_mode, progress=progress)

    def _vals(key):
        return [r[key] for r in rows]

    summ = dict(
        tool=TOOL, rev=REV, obj=str(obj), src_sha16=_sha16(obj),
        line_mm=float(line_mm), thresholds=[float(t) for t in thresholds],
        samples=samples, inside_mode=inside_mode, include_same=bool(include_same),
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
        note="true_depth = 采样点到对方件壳面最近距离的最大值（在对方壳内才计）；0=只是擦过；mm=模型单位×1000",
    )
    if audit:
        summ["audit_winding"] = audit_winding(vrows, thresholds)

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
        with open(os.path.join(outdir, "true_depth_summary.json"), "w", encoding="utf-8") as f:
            json.dump(summ, f, ensure_ascii=False, indent=2)
    return dict(summary=summ, rows=rows, vertex_rows=vrows)


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    pos, kv = parse_kv_argv(argv)
    if not pos:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/selfint_true_depth.py <x.obj> --outdir OUT "
              "[--line-mm 5] [--thresholds 5,13] [--samples vertices|full] [--audit]")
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
                include_same="include_same" in kv,
                audit="audit" in kv,
                si_json=kv.get("si_json"),
                max_pairs=int(kv["max_pairs"]) if kv.get("max_pairs") else None,
                progress=lambda a, b: print("  … %d/%d 对" % (a, b), flush=True))
    s = r["summary"]
    print("TRUE-DEPTH %s：候选跨件对(旧>%.1f mm) %d 对（对角线 %.0f mm）"
          % (os.path.basename(obj), s["line_mm"], s["pairs"], s["diag_mm"]))
    print("  旧口径 >阈值 mm：%s" % s["old_mm"])
    print("  真深度 绕数>5/13 mm：%s（=0 %d 对，最深 %.2f mm）"
          % (s["true_w_mm"], s["true_w_zero"], s["true_w_max_mm"]))
    print("  真深度 奇偶口径：%s（最深 %.2f mm，与绕数不一致 %d 对）"
          % (s["true_p_mm"], s["true_p_max_mm"], s["parity_vs_winding_diff"]))
    if "audit_winding" in s:
        for k, v in s["audit_winding"].items():
            print("  阈值敏感性 %s：%s max %.2f" % (k, v["gt"], v["max_mm"]))
    print("  → %s" % outdir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())