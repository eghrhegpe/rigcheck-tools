#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""selfint_visibility.py — 自交/深穿簇「看不看得见」判据（射线第一命中，纯 Python）

## 为什么有这一件

`si_cluster` 的簇表会给出每簇的代表面（`representative_faces`，最深 3 对），但
「深穿是否外露」此前是一次性 `.work/visibility_check.py`（硬编码本资产路径与 R=1.2）：
从球面均布方向 d、起点 `面心 − d·R` 沿 d 打 Möller–Trumbore 射线，第一个命中的三角
就是它自己 → 该方向可见；`--dirs` 个方向里 ≥1 可见 = 外露。

本工具把它升格为通用 CLI：
  · 输入：任意 OBJ + `si_cluster` 产出的 `cluster_evidence.json`（或同 schema 的 cluster_rows）；
  · `--min-depth-mm`（默认 13）只算 `depth_max ≥ 线` 的簇，`--all` 算全簇；
  · `R` 从模型包围盒对角线导出（不再写死 1.2 m，任何尺度可用）；
  · 标定：随机 `--calib-faces` 面（seed 固定）的「至少一方向可见」比例，与调用方给的
    `--calib-ref`（可省）并列报告；给 `--calib-ref` 时按 `--calib-tol`（默认 0.08）判
    `calibration_ok`，不达标退出码 3（不静默放行）。

## 口径与已知限制

- 射线起点在模型 bbox 外（R = 1.1×对角线）；命中即停（最近命中）。
- 可见是「代表面的可见」，不是整簇：代表面只是最深 3 对的样本；`seen_ratio` 分子是
  至少一方向第一命中为自己的面数。
- 方向数敏感（6/8/12 摆幅约 40%）：默认 8，改变 `--dirs` 的读数不可直接横比。
- 共面/退化三角按 `|a| > 1e-12` 跳过；容差 `--eps`（默认 1e-4，模型单位）。

## 用法

    python _rigcheck/selfint_visibility.py <x.obj> --clusters-json cluster_evidence.json \
        --outdir OUT [--min-depth-mm 13] [--all] [--dirs 8] [--calib-ref 0.736]

输出 `OUT/visibility.json`：calibration、clusters（cid/part_ids/band/raw_pairs/depth_max/
faces/seen_faces/seen_ratio）、deep_pairs、pair 聚合（≥0.5 外露 / 全不可见 / 过半隐藏）。
"""
from __future__ import annotations

import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import numpy as np

from core import si_geom

TOOL = "selfint_visibility"
REV = 1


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


def visible_faces(V, T, face_ids, dirs, radius, eps=1e-4):
    """返回 bool 矩阵 (len(face_ids), len(dirs))：该方向第一命中是否为自己。"""
    v0, v1, v2 = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    e1, e2 = v1 - v0, v2 - v0
    centers = (v0 + v1 + v2) / 3.0
    res = np.zeros((len(face_ids), len(dirs)), dtype=bool)
    for fi, fid in enumerate(face_ids):
        if fid < 0 or fid >= len(T):
            continue
        c = centers[fid]
        for di, d in enumerate(dirs):
            o = c - d * radius
            h = np.cross(np.broadcast_to(d, e2.shape), e2)
            a = np.einsum("ij,ij->i", e1, h)
            ok = np.abs(a) > 1e-12
            f = np.where(ok, 1.0 / np.where(ok, a, 1.0), 0.0)
            s = o - v0
            u = f * np.einsum("ij,ij->i", s, h)
            q = np.cross(s, e1)
            v = f * (q @ d)
            t = f * np.einsum("ij,ij->i", e2, q)
            hit = ok & (u >= -1e-9) & (u <= 1 + 1e-9) & (v >= -1e-9) & (u + v <= 1 + 1e-9) & (t > eps)
            if not hit.any():
                continue
            idx = int(np.argmin(np.where(hit, t, np.inf)))
            res[fi, di] = (idx == fid)
    return res


def analyze(obj, clusters_json, *, outdir=None, min_depth_mm=13.0, all_clusters=False,
            dirs_n=8, calib_faces=800, seed=7, calib_ref=None, calib_tol=0.08, eps=1e-4):
    V, _faces, tris, _t2p = si_geom.load_obj_tris(obj)
    bbox = V.max(axis=0) - V.min(axis=0)
    diag = float(np.linalg.norm(bbox))
    R = 1.1 * diag if diag > 0 else 1.0
    dirs = si_geom.sphere_dirs(int(dirs_n))

    calib = None
    if calib_faces and calib_faces > 0:
        n = min(int(calib_faces), len(tris))
        rng = np.random.default_rng(int(seed))
        sample = rng.choice(len(tris), size=n, replace=False)
        sv = visible_faces(V, tris, sample, dirs, R, eps=eps)
        ratio = float(sv.any(axis=1).mean())
        calib = dict(sample=int(n), seen_ratio=round(ratio, 3), dirs=int(dirs_n), seed=int(seed),
                     radius=round(R, 4), reference=(None if calib_ref is None else float(calib_ref)))
        if calib_ref is not None:
            ok = abs(ratio - float(calib_ref)) <= float(calib_tol)
            calib["ok"] = bool(ok)
            calib["tol"] = float(calib_tol)

    with open(clusters_json, encoding="utf-8") as f:
        ev = json.load(f)
    cluster_rows = ev.get("cluster_rows") or []
    sel = list(cluster_rows) if all_clusters else [r for r in cluster_rows
                                                   if float(r.get("depth_max", 0.0)) >= float(min_depth_mm)]
    rows = []
    for r in sel:
        faces = sorted({int(f) for pair in r.get("representative_faces", []) for f in pair})
        if not faces:
            continue
        vis = visible_faces(V, tris, faces, dirs, R, eps=eps)
        any_seen = vis.any(axis=1)
        rows.append(dict(cid=r.get("cid"), part_ids=r.get("part_ids"), band=r.get("band"),
                         raw_pairs=int(r.get("raw_pairs", 0)), depth_max=r.get("depth_max"),
                         faces=len(faces), seen_faces=int(any_seen.sum()),
                         seen_ratio=round(float(any_seen.mean()), 3)))
    total_pairs = int(sum(r["raw_pairs"] for r in rows))
    out = dict(
        tool=TOOL, rev=REV, obj=str(obj), clusters_json=str(clusters_json),
        min_depth_mm=float(min_depth_mm), all_clusters=bool(all_clusters),
        calibration=calib, clusters=rows, clusters_n=len(rows), pairs=total_pairs,
        pairs_seen=sum(r["raw_pairs"] for r in rows if r["seen_ratio"] >= 0.5),
        pairs_hidden=sum(r["raw_pairs"] for r in rows if r["seen_ratio"] < 0.5),
        pairs_all_hidden=sum(r["raw_pairs"] for r in rows if r["seen_ratio"] == 0.0),
    )
    if outdir:
        os.makedirs(outdir, exist_ok=True)
        with open(os.path.join(outdir, "visibility.json"), "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
    return out


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    pos, kv = parse_kv_argv(argv)
    if not pos or "clusters_json" not in kv:
        print(__doc__.strip().splitlines()[0])
        print("用法：python _rigcheck/selfint_visibility.py <x.obj> --clusters-json cluster_evidence.json --outdir OUT")
        return 2
    obj = pos[0]
    if not os.path.isfile(obj):
        print("selfint_visibility: 找不到 %s" % obj)
        return 2
    outdir = kv.get("outdir") or os.path.join(os.path.dirname(os.path.abspath(obj)), "selfint_visibility")
    r = analyze(obj, kv["clusters_json"], outdir=outdir,
                min_depth_mm=float(kv.get("min_depth_mm", 13.0)),
                all_clusters="all" in kv,
                dirs_n=int(kv.get("dirs", 8)),
                calib_faces=int(kv.get("calib_faces", 800)),
                seed=int(kv.get("seed", 7)),
                calib_ref=float(kv["calib_ref"]) if kv.get("calib_ref") else None,
                calib_tol=float(kv.get("calib_tol", 0.08)),
                eps=float(kv.get("eps", 1e-4)))
    c = r["calibration"]
    print("VISIBILITY %s：%d 簇 / %d 对（≥0.5 外露 %d 对，<0.5 %d 对，全不可见 %d 对）"
          % (os.path.basename(obj), r["clusters_n"], r["pairs"], r["pairs_seen"],
             r["pairs_hidden"], r["pairs_all_hidden"]))
    if c:
        print("  标定：%d 随机面 至少一方向可见 %.3f（参考 %s，dirs %d）"
              % (c["sample"], c["seen_ratio"], c["reference"], c["dirs"]))
    for x in sorted(r["clusters"], key=lambda z: -z["raw_pairs"])[:10]:
        print("  %-12s 对%-4d depth_max %5.1f 面%-2d seen_ratio %.2f"
              % (x["cid"], x["raw_pairs"], x["depth_max"], x["faces"], x["seen_ratio"]))
    print("  → %s" % os.path.join(outdir, "visibility.json"))
    if c and c.get("ok") is False:
        print("  ✗ 标定超出容差：方法不可信，读数只作参考（rc=3）")
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())