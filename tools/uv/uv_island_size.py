# -*- coding: utf-8 -*-
"""uv_island_size.py — UV 岛尺寸分桶统计与双轴汇总图（任意 atlas OBJ）。

    python3 _rigcheck/tools/tools/uv/uv_island_size.py atlas.obj [--json out.json] [--png out.png]

口径：
  - 岛 = uv_peek 的拓扑 UV 岛（共享网格边 + 两端 UV 连续，rev5），并采用 0.1mm 虚拟焊。
  - 按每个岛包含的 3D 面数分 5 桶：≥101（大岛）/ 31–100 / 11–30 / 3–10 / 1–2（微岛）。
    面数分桶比面积线性映射更能暴露「数量多但面积小」的碎片；汇总同时给岛数占比与 3D 面积占比。
  - 面积 = 三角扇展开的 3D 三角形面积和；质心为面积加权，UV 质心为岛内角点算术平均。
  - 渲染建议：大岛用低饱和中性灰，小岛用高饱和顺序色；1–2/3–10 面岛在图上另加固定像素圆点，
    否则亚像素岛在 3D 视图和 UV 图里都看不见。本工具仅出统计与汇总图，不绑具体渲染机位。
"""
import argparse
import collections
import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np

from rigcheck_util import exit_cli, load_obj_faces, load_obj_vt
import uv_peek
from proc_io import write_json  # noqa: E402

BUCKET_NAMES = ["≥101 面 · 大岛", "31–100 面", "11–30 面", "3–10 面", "1–2 面 · 微岛"]
BUCKET_SHORT = ["大岛 ≥101面", "31–100面", "11–30面", "3–10面", "微岛 1–2面"]
BUCKET_COLORS = ["#c9ced6", "#0072b2", "#009e73", "#e69f00", "#cc79a7"]


def face_bucket(n_faces: int) -> int:
    if n_faces >= 101:
        return 0
    if n_faces >= 31:
        return 1
    if n_faces >= 11:
        return 2
    if n_faces >= 3:
        return 3
    return 4


def _poly_area_centroid(verts, face_vi):
    """多边形（1-based 顶点索引列表）的面积与面积加权质心。"""
    p0 = verts[face_vi[0] - 1]
    area = 0.0
    cx = cy = cz = 0.0
    for k in range(1, len(face_vi) - 1):
        pa = verts[face_vi[k] - 1]
        pb = verts[face_vi[k + 1] - 1]
        ax, ay, az = pa[0] - p0[0], pa[1] - p0[1], pa[2] - p0[2]
        bx, by, bz = pb[0] - p0[0], pb[1] - p0[1], pb[2] - p0[2]
        cxx = ay * bz - az * by
        cyy = az * bx - ax * bz
        czz = ax * by - ay * bx
        a = 0.5 * math.sqrt(cxx * cxx + cyy * cyy + czz * czz)
        area += a
        cx += a * (p0[0] + pa[0] + pb[0]) / 3.0
        cy += a * (p0[1] + pa[1] + pb[1]) / 3.0
        cz += a * (p0[2] + pa[2] + pb[2]) / 3.0
    if area <= 1e-18:
        n = len(face_vi)
        return 0.0, [sum(verts[v - 1][i] for v in face_vi) / n for i in range(3)]
    return area, [cx / area, cy / area, cz / area]


_IslandContext = collections.namedtuple(
    '_IslandContext',
    'faces_v faces_vt verts vts areas3 centroids3 total_area face_bucket_out face_island_out')


def _island_record(ctx, iid, r, groups):
    """单个岛的分桶、面积/质心、UV 中心与 3D 包围盒，并回填逐面桶/岛编号。"""
    verts, vts = ctx.verts, ctx.vts
    faces_v, faces_vt = ctx.faces_v, ctx.faces_vt
    areas3, centroids3 = ctx.areas3, ctx.centroids3
    g = groups[r]
    fc = len(g)
    b = face_bucket(fc)
    a3 = sum(areas3[f] for f in g)
    cx = cy = cz = 0.0
    us, vs = [], []
    bmin = [float("inf")] * 3
    bmax = [float("-inf")] * 3
    for f in g:
        w = areas3[f]
        cx += centroids3[f][0] * w
        cy += centroids3[f][1] * w
        cz += centroids3[f][2] * w
        for v in faces_v[f]:
            p = verts[v - 1]
            for k in range(3):
                if p[k] < bmin[k]: bmin[k] = p[k]
                if p[k] > bmax[k]: bmax[k] = p[k]
        for t in faces_vt[f]:
            if t is not None and 1 <= t <= len(vts):
                u, vv = vts[t - 1]
                us.append(u); vs.append(vv)
        ctx.face_bucket_out[f] = b
        ctx.face_island_out[f] = iid
    c3 = [cx / a3, cy / a3, cz / a3] if a3 > 1e-18 else [
        sum(verts[v - 1][k] for f in g for v in faces_v[f]) /
        max(1, sum(len(faces_v[f]) for f in g)) for k in range(3)]
    return {
        "id": iid,
        "root": int(r) if isinstance(r, (int, np.integer)) else r,
        "faces": fc,
        "bucket": b,
        "area3": round(a3, 6),
        "area3_frac": round(a3 / ctx.total_area, 6) if ctx.total_area > 0 else 0.0,
        "centroid3": [round(x, 5) for x in c3],
        "centroid_uv": [round(sum(us) / len(us), 5), round(sum(vs) / len(vs), 5)] if us else [0.0, 0.0],
        "bbox3": [[round(bmin[k], 4), round(bmax[k], 4)] for k in range(3)],
    }


def _build_summary(islands):
    summary = {}
    for b in range(5):
        sel = [x for x in islands if x["bucket"] == b]
        summary[b] = {
            "name": BUCKET_NAMES[b],
            "islands": len(sel),
            "islands_frac": round(len(sel) / max(1, len(islands)), 4),
            "faces": sum(x["faces"] for x in sel),
            "area3_frac": round(sum(x["area3_frac"] for x in sel), 4),
        }
    return summary


def compute(obj_path: str):
    verts, vts, faces = load_obj_vt(obj_path)
    _nv, _coords, _raw_faces, remap, _weld_nv = load_obj_faces(obj_path)
    n_faces = len(faces)
    if n_faces == 0:
        raise ValueError("OBJ 没有面: %s" % obj_path)

    faces_v, faces_vt = [], []
    for vi, ti in faces:
        faces_v.append(list(vi))
        faces_vt.append(list(ti) if ti else [None] * len(vi))
    roots, _count = uv_peek.uv_topo_face_labels(
        faces_v, faces_vt, vts, len(verts), weld_remap=remap)

    areas3 = [0.0] * n_faces
    centroids3 = [[0.0, 0.0, 0.0]] * n_faces
    for fi in range(n_faces):
        areas3[fi], centroids3[fi] = _poly_area_centroid(verts, faces_v[fi])
    total_area = sum(areas3)

    groups = {}
    for fi, r in enumerate(roots):
        if r is not None:
            groups.setdefault(r, []).append(fi)
    roots_sorted = sorted(groups, key=lambda r: (-len(groups[r]), r))

    face_bucket_out = [0] * n_faces
    face_island_out = [0] * n_faces
    ctx = _IslandContext(faces_v, faces_vt, verts, vts, areas3, centroids3,
                         total_area, face_bucket_out, face_island_out)
    islands = [_island_record(ctx, iid, r, groups) for iid, r in enumerate(roots_sorted)]

    summary = _build_summary(islands)
    n_small = sum(1 for x in islands if x["faces"] < 101)
    return {
        "obj": os.path.abspath(obj_path),
        "n_islands": len(islands),
        "n_faces": n_faces,
        "n_small_islands": n_small,
        "small_area3_frac": round(sum(x["area3_frac"] for x in islands if x["faces"] < 101), 4),
        "buckets": BUCKET_NAMES,
        "bucket_thresholds_faces": [101, 31, 11, 3, 1],
        "summary": summary,
        "islands": islands,
        "face_bucket": face_bucket_out,
        "face_island": face_island_out,
    }


def plot_summary(data, out_png):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "DejaVu Sans"]
    plt.rcParams["axes.unicode_minus"] = False
    fig, ax = plt.subplots(figsize=(10.5, 4.6), dpi=160)
    x = np.arange(5)
    cnt = [data["summary"][b]["islands"] for b in range(5)]
    area = [data["summary"][b]["area3_frac"] * 100 for b in range(5)]
    ax.bar(x - 0.19, cnt, width=0.38, color=BUCKET_COLORS, label="岛数（个）")
    ax.set_xticks(x)
    ax.set_xticklabels(BUCKET_SHORT, fontsize=11)
    ax.set_ylabel("岛数（个）")
    ax.set_ylim(0, max(cnt or [1]) * 1.28)
    for i, v in enumerate(cnt):
        ax.text(i - 0.19, v + max(cnt or [1]) * 0.015, str(v), ha="center", fontsize=10)
    ax2 = ax.twinx()
    ax2.bar(x + 0.19, area, width=0.38, color="#b9bec7", edgecolor="#555", hatch="//", label="3D 面积占比（%）")
    ax2.set_ylabel("3D 表面积占比（%）")
    ax2.set_ylim(0, max(5.0, max(area) * 1.15))
    for i, v in enumerate(area):
        if v >= 0.1:
            ax2.text(i + 0.19, v + max(5.0, max(area) * 0.02), "%.2f%%" % v, ha="center", fontsize=9)
    title = "UV 岛尺寸分桶（%d 岛）：大岛 %d 个占 %.2f%% 面积，小岛 %d 个占 %.2f%%" % (
        data["n_islands"], data["summary"][0]["islands"], data["summary"][0]["area3_frac"] * 100,
        data["n_small_islands"], data["small_area3_frac"] * 100)
    ax.set_title(title, fontsize=12)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper right", frameon=False)
    plt.tight_layout()
    os.makedirs(os.path.dirname(os.path.abspath(out_png)) or ".", exist_ok=True)
    fig.savefig(out_png, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out_png


def main(argv=None):
    ap = argparse.ArgumentParser(description="UV 岛按面数分桶统计（共享拓扑 UV 岛口径）")
    ap.add_argument("obj")
    ap.add_argument("--json", default="")
    ap.add_argument("--png", default="")
    a = ap.parse_args(argv)
    data = compute(a.obj)
    print("UVSIZE %s｜岛 %d｜面 %d" % (os.path.basename(a.obj), data["n_islands"], data["n_faces"]))
    for b in range(5):
        s = data["summary"][b]
        print("  B%d %-16s %4d 岛 (%5.1f%%)  %7d 面  面积 %6.2f%%" % (
            b, s["name"], s["islands"], s["islands_frac"] * 100, s["faces"], s["area3_frac"] * 100))
    print("  小岛(<101面) %d 个 (%.1f%%) 仅占面积 %.2f%%" % (
        data["n_small_islands"], 100.0 * data["n_small_islands"] / max(1, data["n_islands"]),
        data["small_area3_frac"] * 100))
    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)) or ".", exist_ok=True)
        write_json(a.json, data, indent=1)
    if a.png:
        plot_summary(data, a.png)
        print("  图: %s" % a.png)
    return 0


if __name__ == "__main__":
    sys.exit(exit_cli(main))
