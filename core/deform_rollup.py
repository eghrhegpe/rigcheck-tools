# -*- coding: utf-8 -*-
"""角色/部件/网格三级形变度量（纯逻辑，不 import bpy）。

解决「同一几何按材质拆件后判词变化」：
  - global：把全部网格的边样本并起来算分位数（与件数/分件边界无关）；
  - semantic part：按语义部件（body/hair/clothing/accessories）并样本算分位数；
  - worst_mesh：每网格最坏值，只作定位/兼容旧读数，不单独当正式判据；
  - exceedance_ratio：超过阈值的边占比。
判词默认用 worst_part_p99 + global max/min（三者均对拆分不变），不直接用 worst_mesh。
"""
from __future__ import annotations

import numpy as np

from core.metrics import quantile


def _cat(values):
    if values is None:
        return np.zeros(0, dtype=float)
    if isinstance(values, (list, tuple)):
        arrs = []
        for v in values:
            if v is None:
                continue
            a = np.asarray(v, dtype=float).ravel()
            if a.size:
                arrs.append(a)
        return np.concatenate(arrs) if arrs else np.zeros(0, dtype=float)
    return np.asarray(values, dtype=float).ravel()


def _stretch_stats(values, threshold):
    a = _cat(values)
    if not a.size:
        return {"stretch_p99": 1.0, "stretch_max": 1.0, "edges": 0,
                "edges_gt_threshold": 0, "exceedance_ratio": 0.0}
    gt = int((a > threshold).sum())
    return {"stretch_p99": float(quantile(a, 0.99)),
            "stretch_max": float(a.max()),
            "edges": int(a.size),
            "edges_gt_threshold": gt,
            "exceedance_ratio": float(gt) / float(a.size)}


def _collapse_stats(values):
    a = _cat(values)
    if not a.size:
        return {"collapse_min": 1.0, "collapse_p1": 1.0, "triangles": 0}
    return {"collapse_min": float(a.min()), "collapse_p1": float(quantile(a, 0.01)),
            "triangles": int(a.size)}


def rollup_deformation(mesh_samples, part_of=None, stretch_threshold=2.0):
    """mesh_samples: {网格名: {"stretch": 边比值数组, "collapse": 三角面积比数组}}。

    返回 global / worst_mesh / worst_part / parts / meshes 五组读数，以及四个
    顶层摘要键（global_p99 / worst_mesh_p99 / worst_part_p99 / exceedance_ratio）。
    """
    samples = {k: v for k, v in (mesh_samples or {}).items()}
    if callable(part_of):
        part_for = lambda n: part_of(n) or "body"
    else:
        mapping = dict(part_of or {})
        part_for = lambda n: mapping.get(n, "body")

    mesh_rows = {}
    part_names = {}
    for name in sorted(samples):
        smp = samples[name] or {}
        st = _stretch_stats(smp.get("stretch"), stretch_threshold)
        co = _collapse_stats(smp.get("collapse"))
        mesh_rows[name] = {**st, **co, "part": part_for(name)}
        part_names.setdefault(part_for(name), []).append(name)

    parts = {}
    for part, names in sorted(part_names.items()):
        st = _stretch_stats([samples[n].get("stretch") for n in names], stretch_threshold)
        co = _collapse_stats([samples[n].get("collapse") for n in names])
        parts[part] = {**st, **co, "meshes": sorted(names)}

    st_g = _stretch_stats([(samples[n] or {}).get("stretch") for n in samples], stretch_threshold)
    co_g = _collapse_stats([(samples[n] or {}).get("collapse") for n in samples])
    global_row = {**st_g, **co_g}

    worst_mesh_name = max(mesh_rows, key=lambda n: (mesh_rows[n]["stretch_p99"], n)) if mesh_rows else None
    worst_part_name = max(parts, key=lambda p: (parts[p]["stretch_p99"], p)) if parts else None
    worst_mesh = ({"mesh": worst_mesh_name, **{k: mesh_rows[worst_mesh_name][k]
                  for k in ("stretch_p99", "stretch_max", "collapse_min", "collapse_p1", "part")}}
                  if worst_mesh_name else None)
    worst_part = ({"part": worst_part_name, **{k: parts[worst_part_name][k]
                  for k in ("stretch_p99", "stretch_max", "collapse_min", "collapse_p1")}}
                  if worst_part_name else None)
    return {
        "global": global_row,
        "worst_mesh": worst_mesh,
        "worst_part": worst_part,
        "parts": parts,
        "meshes": mesh_rows,
        "global_p99": global_row["stretch_p99"],
        "worst_mesh_p99": worst_mesh["stretch_p99"] if worst_mesh else 1.0,
        "worst_part_p99": worst_part["stretch_p99"] if worst_part else 1.0,
        "exceedance_ratio": global_row["exceedance_ratio"],
    }


def verdict_reasons(metrics, stretch_p99_max=1.2, stretch_max_max=2.0, collapse_min_min=0.2):
    """按拆分不变指标给判词原因；返回 (level, reasons)，level ∈ OK/WARN/FAIL。"""
    reasons = []
    level = "OK"
    p99 = metrics.get("worst_part_p99", 1.0)
    smax = metrics.get("global", {}).get("stretch_max", 1.0)
    cmin = metrics.get("global", {}).get("collapse_min", 1.0)
    if p99 > stretch_p99_max:
        reasons.append("stretch_p99_part %.2f>%.2f" % (p99, stretch_p99_max))
        level = "WARN"
    if smax > stretch_max_max:
        reasons.append("stretch_max %.2f>%.2f" % (smax, stretch_max_max))
        level = "FAIL"
    if cmin < collapse_min_min:
        reasons.append("collapse %.2f<%.2f" % (cmin, collapse_min_min))
        level = "FAIL"
    return level, reasons
