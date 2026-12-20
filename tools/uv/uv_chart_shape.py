# -*- coding: utf-8 -*-
"""uv_chart_shape.py — UV 岛「形状」读数：紧凑度、长宽比、包围盒填充率、图集利用率

为什么单独量这个：片数降下来以后，下一个卡点是「岛长什么样」。
OptCuts 把缝压到最短，代价常常是把岛拉成细长条——片少不等于好打包，
细长条在图集里会留一堆空档。这里把这个代价量化出来。

四个读数（每个岛各算一份，再给「面积加权中位数」）：
  compactness = 4πA / P²      1.0 = 圆；长条会掉到 0.5 以下
  fill        = A / 包围盒面积 岛在包围盒里填得多满
  elong       = sqrt(λ1/λ2)   UV 顶点的 PCA 主轴比，越大越细长
  area_frac   = A / 整张图集包围盒面积

用法：
  python3 uv_chart_shape.py a.obj [b.obj ...] [--json out.json]
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import exit_cli  # noqa: E402
import argparse
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

import uv_peek
from proc_io import write_json  # noqa: E402
from core import uv_obj_io as _obj_io  # noqa: E402


# 单源 adapter：uv_obj_io.contract_tri_corners（core.mesh_io 解析）
load_obj = _obj_io.contract_tri_corners


def _boundary_perimeter(face_ids, vkey):
    """只出现一次的无向边长之和；边按焊后顶点与四舍五入到 5 位的 UV 角键判等。"""
    ecount = {}
    for fi in face_ids:
        keys = [vkey(fi, i) for i in range(3)]
        for i in range(3):
            e = tuple(sorted((keys[i], keys[(i + 1) % 3])))
            ecount[e] = ecount.get(e, 0) + 1
    per = 0.0
    for (ka, kb), c in ecount.items():
        if c == 1:
            per += float(math.hypot(ka[1] - kb[1], ka[2] - kb[2]))
    return per


def _shape_geometry(UV, tri_block, per, area):
    """由岛内面块、周长、面积计算 (compactness, fill, elong)。"""
    pts = UV[np.unique(tri_block)]
    span = pts.max(0) - pts.min(0)
    bbox = max(float(span[0] * span[1]), 1e-12)
    ctr = pts - pts.mean(0)
    cov = ctr.T @ ctr / max(len(pts), 1)
    w = np.linalg.eigvalsh(cov)
    elong = math.sqrt(max(w[1], 1e-12) / max(w[0], 1e-12))
    compactness = 4 * math.pi * area / max(per * per, 1e-12)
    return compactness, area / bbox, elong


def chart_stats(UV, tris, labels, pos, vkey):
    """tris: (m,3) 的 uv 索引；labels: 每个面所属岛

    边界边按「角键」(网格顶点, round(uv,5)) 判等，不按 vt 索引——
    导出件常常一个面一套 vt，按索引判会让每条边都算边界，周长虚高。
    """
    out = []
    for lab in np.unique(labels):
        sel = labels == lab
        t = UV[tris[sel]]                       # (k,3,2)
        a = np.abs((t[:, 1, 0] - t[:, 0, 0]) * (t[:, 2, 1] - t[:, 0, 1])
                   - (t[:, 2, 0] - t[:, 0, 0]) * (t[:, 1, 1] - t[:, 0, 1])) / 2.0
        area = float(a.sum())
        if area <= 1e-12:
            continue
        per = _boundary_perimeter(np.where(sel)[0], vkey)
        compactness, fill, elong = _shape_geometry(UV, tris[sel], per, area)
        out.append({
            "area": area,
            "compactness": compactness,
            "fill": fill,
            "elong": elong,
        })
    return out

def weighted_median(values, weights):
    if not values:
        return 0.0
    v = np.asarray(values, float)
    w = np.asarray(weights, float)
    order = np.argsort(v)
    v, w = v[order], w[order]
    c = np.cumsum(w) / w.sum()
    return float(v[np.searchsorted(c, 0.5)])


def _welded_chart_data(V, UV, tris, pos):
    """焊后重建岛标签与边界角键；丢弃不属于任何岛的面。"""
    from core.mesh_io import weld_remap
    remap = weld_remap(V[:, 0], V[:, 1], V[:, 2])
    pos_w = np.array([[remap.get(int(v) + 1, int(v) + 1) - 1 for v in row] for row in pos], np.int64)
    roots, n_chart = uv_peek.uv_island_labels((pos + 1).tolist(), (tris + 1).tolist(),
                                              UV.tolist(), len(V), weld_remap=remap)
    keep = [i for i, r in enumerate(roots) if r]
    labels = np.array([roots[i][0] for i in keep], np.int64)
    tris = tris[keep]
    pos = pos_w[keep]
    ck = [[(int(pos[fi, i]), round(float(UV[tris[fi, i], 0]), 5), round(float(UV[tris[fi, i], 1]), 5))
           for i in range(3)] for fi in range(len(tris))]
    return labels, tris, pos, ck


def _chart_report(path, UV, stats):
    area = np.array([s["area"] for s in stats])
    total_bbox = float((UV[:, 0].max() - UV[:, 0].min()) * (UV[:, 1].max() - UV[:, 1].min()))
    return {
        "file": os.path.basename(path),
        "charts": len(stats),
        "uv_area_frac": float(area.sum() / max(total_bbox, 1e-12)),
        "compactness_wmed": weighted_median([s["compactness"] for s in stats], area),
        "fill_wmed": weighted_median([s["fill"] for s in stats], area),
        "elong_wmed": weighted_median([s["elong"] for s in stats], area),
        "charts_detail": stats,
    }


def measure(path):
    V, UV, F = load_obj(path)
    if len(UV) == 0:
        raise SystemExit("%s 没有 vt" % path)
    tris = np.array([[c[1] for c in f] for f in F], np.int64)
    pos = np.array([[c[0] for c in f] for f in F], np.int64)
    # 岛判定与闸门同源：0.1mm 虚拟焊接后走 uv_peek 唯一拓扑口径；
    # 边界周长也按焊后顶点键算，避免未焊重复顶点把每条共享边误算成边界。
    labels, tris, pos, ck = _welded_chart_data(V, UV, tris, pos)
    stats = chart_stats(UV, tris, labels, pos, lambda fi, i: ck[fi][i])
    if not stats:
        raise SystemExit("%s 没有有效岛" % path)
    return _chart_report(path, UV, stats)

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("objs", nargs="+")
    ap.add_argument("--json", default=None)
    args = ap.parse_args(argv)
    rows = []
    for p in args.objs:
        r = measure(p)
        rows.append(r)
        print("UVSHAPE %-22s｜岛 %3d｜利用率 %5.1f%%｜紧凑度 %.3f｜填充 %.3f｜细长比 %.2f"
              % (r["file"], r["charts"], r["uv_area_frac"] * 100,
                 r["compactness_wmed"], r["fill_wmed"], r["elong_wmed"]))
    if args.json:
        write_json(args.json, rows, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(exit_cli(main))
