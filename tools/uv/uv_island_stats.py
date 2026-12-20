"""UV 岛面积分布读数：逐 UV 岛面积、Top-N 覆盖率、唯一覆盖率栅格、布局 PNG。

用法:
  python -I uv_island_stats.py <obj> [--png out.png] [--json out.json] [--res 2048]

口径:
  - 岛 = UV 空间里「顶点 + 坐标」连通（坐标键口径，与 uv_peek.uv_island_count 同源）；
    同坐标/异 vt 索引的缝角并到同一岛，不再按 vt 索引判等——后者与权威口径分叉，
    同一缝件会多报一档岛数（R38-F43）。
  - `islands_welded` = 0.1mm 虚拟焊接口径（与 uv_peek rev3 对齐；判闸门用这个）。
  - 面积 = 岛内三角形 UV 面积之和（重叠面积被重复计入，是"占地"不是"唯一覆盖"）；
  - unique_coverage = 栅格化后被覆盖的像素比例（唯一口径，反映真实利用率）；
  - topN_coverage = 面积最大的前 N 个岛覆盖的面积占所有岛面积的比例。

R38-F46：整脚本收进 main()（导入不再执行断言），无参回 usage + rc=2，
不再裸 IndexError；控制台编码走 ensure_utf8_stdio。
"""

import json
import os
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
import numpy as np

import rigcheck_util  # noqa: E402  （load_obj_faces 焊接映射唯一实现）
import uv_peek  # noqa: E402  （岛口径唯一实现：uv_island_labels / parse_uv）

TOOL_REV = 2   # rev2（R38-F43）：岛口径改坐标键 + 增 islands_welded 双口径
from collections import namedtuple

_RasterCtx = namedtuple("_RasterCtx", "u0 v0 scale W H")


def _raster_tri(img_or_mask, uv, tri, ctx, color=None):
    """把一个 UV 三角形按像素中心采样写进 mask（或 RGB 图）。"""
    a, b, c = tri
    u0, v0, scale, W, H = ctx
    x = np.array([uv[a, 0], uv[b, 0], uv[c, 0]])
    y = np.array([uv[a, 1], uv[b, 1], uv[c, 1]])
    x = (x - u0) * scale
    y = (y - v0) * scale
    xmin, xmax = max(int(np.floor(x.min())), 0), min(int(np.ceil(x.max())), W - 1)
    ymin, ymax = max(int(np.floor(y.min())), 0), min(int(np.ceil(y.max())), H - 1)
    if xmax < xmin or ymax < ymin:
        return
    xs = np.arange(xmin, xmax + 1) + 0.5
    ys = np.arange(ymin, ymax + 1) + 0.5
    X, Y = np.meshgrid(xs, ys)
    d = ((y[1] - y[2]) * (x[0] - x[2]) + (x[2] - x[1]) * (y[0] - y[2]))
    if abs(d) < 1e-12:
        return
    w0 = ((y[1] - y[2]) * (X - x[2]) + (x[2] - x[1]) * (Y - y[2])) / d
    w1 = ((y[2] - y[0]) * (X - x[2]) + (x[0] - x[2]) * (Y - y[2])) / d
    w2 = 1.0 - w0 - w1
    inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
    if color is None:
        img_or_mask[ymin:ymax + 1, xmin:xmax + 1] |= inside
    else:
        img_or_mask[ymin:ymax + 1, xmin:xmax + 1][inside] = color


def _island_layout(src, faces_v, faces_vt, vts, v_count):
    """按坐标键口径标岛并返回紧凑岛号映射；同时给出焊接口径岛数。"""
    corners, n_islands = uv_peek.uv_island_labels(faces_v, faces_vt, vts, v_count)
    _nv, _coords, _fs, remap, _nw = rigcheck_util.load_obj_faces(str(src))
    n_islands_welded = uv_peek.uv_island_labels(
        faces_v, faces_vt, vts, v_count, weld_remap=remap)[1]
    lab, island_of_face = {}, [None] * len(faces_v)
    for fi, cs in enumerate(corners):
        if not cs:
            continue
        if cs[0] not in lab:
            lab[cs[0]] = len(lab)
        island_of_face[fi] = lab[cs[0]]
    return corners, n_islands, n_islands_welded, island_of_face, len(lab)


def _triangulate(faces_vt, corners, island_of_face, n_vt):
    """扇形三角化每个有效面，返回 UV 顶点三元组与所属紧凑岛号。"""
    tri_vt, tri_island = [], []
    for fi, cs in enumerate(corners):
        if not cs:
            continue
        t0s = [t - 1 if t > 0 else n_vt + t for t in faces_vt[fi]]
        if any(not (0 <= t < n_vt) for t in t0s):
            continue
        for k in range(1, len(t0s) - 1):
            tri_vt.append((t0s[0], t0s[k], t0s[k + 1]))
            tri_island.append(island_of_face[fi])
    return tri_vt, tri_island


def _island_areas(uv, tri_vt, tri_island, n_islands):
    """逐岛累计 UV 三角形面积（重叠面积重复计入）。"""
    area = np.zeros(n_islands)
    for (a, b, c), isl in zip(tri_vt, tri_island):
        p0, p1, p2 = uv[a], uv[b], uv[c]
        ar = 0.5 * abs((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p2[0] - p0[0]) * (p1[1] - p0[1]))
        area[isl] += ar
    return area


def _area_distribution(area):
    """汇总 Top-N 覆盖率、≥2% 大岛数与正面积排序。"""
    order = np.argsort(-area)
    total = area.sum()
    top = {n: float(area[order[:n]].sum() / total) for n in (1, 5, 10, 20, 50, 100)} if total else \
        {n: 0.0 for n in (1, 5, 10, 20, 50, 100)}
    big = int((area >= 0.02 * total).sum()) if total > 0 else 0   # ≥图集面积 2% 的岛（全零面积时 0）
    sizes = np.sort(area[area > 0])[::-1]
    return {"total": total, "top": top, "big": big, "sizes": sizes}


def _raster_context(uv, res):
    """把 UV 包围盒映射到栅格坐标系。"""
    u0, u1 = uv[:, 0].min(), uv[:, 0].max()
    v0, v1 = uv[:, 1].min(), uv[:, 1].max()
    su = (u1 - u0) or 1.0
    sv = (v1 - v0) or 1.0
    scale = res / max(su, sv)
    return _RasterCtx(u0, v0, scale, int(su * scale) + 1, int(sv * scale) + 1)


def _raster_mask(uv, tri_vt, ctx):
    """唯一覆盖率栅格；超大件只栅格前 40 万三角（与旧版一致）。"""
    grid = np.zeros((ctx.H, ctx.W), dtype=bool)
    for tri in tri_vt[:400000]:
        _raster_tri(grid, uv, tri, ctx)
    return grid


def _render_layout_png(png_out, raster, area):
    """按岛着色画布局 PNG；大岛高亮。raster = (uv, tri_vt, tri_island, ctx)。"""
    from PIL import Image  # 延迟导入：只要读数不渲图时不需要 Pillow
    uv, tri_vt, tri_island, ctx = raster
    img = np.zeros((ctx.H, ctx.W, 3), dtype=np.uint8)
    rng = np.random.default_rng(7)
    colors = rng.integers(40, 255, size=(max(len(area), 1), 3), dtype=np.uint8)
    colors[np.argsort(-area)[:20]] = np.array([255, 90, 60], dtype=np.uint8)
    for tri, isl in zip(tri_vt[:400000], tri_island):
        _raster_tri(img, uv, tri, ctx, color=colors[isl])
    Image.fromarray(img).save(png_out)


def _parse_options(argv):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__)
        return None

    def getopt(flag, default=None):
        return argv[argv.index(flag) + 1] if flag in argv else default

    return dict(src=Path(argv[0]), res=int(getopt("--res", "2048")),
                png_out=getopt("--png"), json_out=getopt("--json"))


def _load_obj(src):
    # ---- 读 OBJ（解析走 uv_peek.parse_uv 单源；负索引在其内部归一）----
    faces_v, faces_vt, vts, v_count, _mtllib, _tex = uv_peek.parse_uv(str(src))
    if not vts:
        print("uv_island_stats: vt=0（无 UV）")
        return None
    return faces_v, faces_vt, vts, v_count


def _measure_layout(src, res, png_out, loaded):
    faces_v, faces_vt, vts, v_count = loaded
    n_vt = len(vts)
    uv = np.array(vts, dtype=np.float64)
    print(f"vt={n_vt} faces={len(faces_v)}")
    corners, n_islands, n_islands_welded, island_of_face, n_isl_used = _island_layout(
        src, faces_v, faces_vt, vts, v_count)
    tri_vt, tri_island = _triangulate(faces_vt, corners, island_of_face, n_vt)
    area = _island_areas(uv, tri_vt, tri_island, n_isl_used)
    dist = _area_distribution(area)
    ctx = _raster_context(uv, res)
    uniq = float(_raster_mask(uv, tri_vt, ctx).mean())
    if png_out:
        _render_layout_png(png_out, (uv, tri_vt, tri_island, ctx), area)
    total, sizes = dist["total"], dist["sizes"]
    res_d = {
        "file": src.name,
        "tool_rev": TOOL_REV,
        "vt": n_vt,
        "faces": len(faces_v),
        "triangles": len(tri_vt),
        # 岛数三键：islands = 坐标键原始口径（= uv_peek.uv_islands）；
        # islands_welded = 0.1mm 焊后口径（判闸门用这个）；islands_raw 为旧键兼容别名。
        "islands": n_islands,
        "islands_welded": n_islands_welded,
        "islands_raw": n_islands,
        "uv_total_area": float(total),
        "topN_coverage": dist["top"],
        "islands_ge_2pct": dist["big"],
        "largest_island_pct": float(sizes[0] / total) if len(sizes) and total else 0.0,
        "median_island_pct": float(np.median(sizes) / total) if len(sizes) and total else 0.0,
        "unique_coverage": uniq,
        "grid": [ctx.W, ctx.H],
    }
    return res_d


def main(argv=None):
    opts = _parse_options(argv)
    if opts is None:
        return 2
    src = opts["src"]
    if not src.is_file():
        print(f"uv_island_stats: 文件不存在：{src}")
        return 1
    loaded = _load_obj(src)
    if loaded is None:
        return 1
    res_d = _measure_layout(src, opts["res"], opts["png_out"], loaded)
    print(json.dumps(res_d, ensure_ascii=False, indent=2))
    if opts["json_out"]:
        write_json(Path(opts["json_out"]), res_d, indent=2)
    return 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()
    raise SystemExit(main())
