# -*- coding: utf-8 -*-
"""tools/part/pixlib.py — 纯 numpy 像素掩膜判据（**不含 bpy**，系统 python 可直接单测）

为什么存在（2026-12-07）：同一套 bbox / 连通块 / IoU 此前在两侧各写一份——
`shotlib`（Blender 侧，给 silhouette_regress / part_sweep 用）与 `shot_diff`（系统 python 侧，
给两目录比对用）——而且空集语义相反：`shotlib.iou` 空并集返回 0.0，`shot_diff.iou` 返回 1.0。
同一个名字、相反的含义，读的人必踩。

这里不是「再写第三份 IoU」，而是把两种**用途不同**的语义分开命名，谁都不许再用裸 `iou`：

- `iou_geom(a, b)`：两张几何掩膜互比。空并集 = **0.0**（「没有重合」就是 0）。
  silhouette_regress / geom_diff 要这个口径，`shotlib.iou` 保持原样并转调这里。
- `iou_fg(a, b)`：先回答「前景本身可不可信」。任一为空 → **None**（「不知道」，不是 0 也不是 1）。
  shot_diff 要这个口径——两张空掩膜算 IoU=1.0 正是「整件衣料飞了还报 OK」的根。

判据函数一律不读盘、不碰 bpy、不打印，返回值可 JSON 化。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import numpy as np


def bbox(mask) -> list | None:
    """[x0, y0, x1, y1]（含端点）；全空返回 None。"""
    m = np.asarray(mask, bool)
    ys, xs = np.where(m)
    if not len(xs):
        return None
    return [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())]


def bbox_delta(a: list | None, b: list | None) -> int | None:
    """两 bbox 四边的最大绝对差；任一侧为空返回 None。用来判「是不是同一帧」。"""
    if a is None or b is None:
        return None
    return int(max(abs(a[i] - b[i]) for i in range(4)))


def iou_geom(a, b) -> float:
    """几何掩膜互比：空并集 = 0.0（`shotlib.iou` 的口径，别拿它判「前景可信度」）。"""
    a = np.asarray(a, bool)
    b = np.asarray(b, bool)
    u = np.logical_or(a, b).sum()
    if not u:
        return 0.0
    return float(np.logical_and(a, b).sum() / u)


def iou_fg(a, b) -> float | None:
    """前景 IoU：任一掩膜为空 → None（「未测」）。空并集**不许**返回 1.0。"""
    a = np.asarray(a, bool)
    b = np.asarray(b, bool)
    if not a.any() or not b.any():
        return None
    u = np.logical_or(a, b).sum()
    return float(np.logical_and(a, b).sum() / u)


def components(mask, min_px: int = 1, max_components: int = 64) -> dict:
    """二值图 4 邻域连通块，按像素数降序。

    返回 `{"n", "px_total", "components": [{px, bbox, w, h, fill, elongation}...]}`，
    最多 `max_components` 块，其余只计入 `n`。`fill` = 块像素 / 外接框面积（1.0 = 实心矩形），
    `elongation` = 长边/短边（≥1），细长条是裂缝的形状特征。
    """
    m = np.asarray(mask, bool)
    ys, xs = np.where(m)
    n = len(xs)
    if not n:
        return {"n": 0, "px_total": 0, "components": []}
    h, w = m.shape
    idx = np.full(m.shape, -1, np.int64)
    idx[ys, xs] = np.arange(n)
    parent = np.arange(n)

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i in range(n):
        if xs[i] + 1 < w:
            j = idx[ys[i], xs[i] + 1]
            if j >= 0:
                union(i, j)
        if ys[i] + 1 < h:
            j = idx[ys[i] + 1, xs[i]]
            if j >= 0:
                union(i, j)

    roots = np.array([find(i) for i in range(n)])
    uniq, inv = np.unique(roots, return_inverse=True)
    sizes = np.bincount(inv)
    minx = np.full(len(uniq), w)
    maxx = np.full(len(uniq), -1)
    miny = np.full(len(uniq), h)
    maxy = np.full(len(uniq), -1)
    np.minimum.at(minx, inv, xs)
    np.maximum.at(maxx, inv, xs)
    np.minimum.at(miny, inv, ys)
    np.maximum.at(maxy, inv, ys)

    out = []
    for k in range(len(uniq)):
        cw = int(maxx[k] - minx[k] + 1)
        ch = int(maxy[k] - miny[k] + 1)
        long_side, short_side = max(cw, ch), max(1, min(cw, ch))
        px = int(sizes[k])
        out.append({"px": px,
                    "bbox": [int(minx[k]), int(miny[k]), int(maxx[k]), int(maxy[k])],
                    "w": cw, "h": ch,
                    "fill": round(px / float(cw * ch), 4),
                    "elongation": round(long_side / float(short_side), 3)})
    out = [c for c in out if c["px"] >= int(min_px)]
    out.sort(key=lambda c: -c["px"])
    return {"n": len(out), "px_total": n, "components": out[:int(max_components)]}


# 裂缝判据（形状硬门槛，不做「像不像裂缝」的语义猜测）：
# 宽 ≤2px、长 ≥24px、长宽比 ≥6 —— 1px 接缝/撕裂在 1024 图上基本落在这个盒子里。
SEAM_MAX_WIDTH = 2
SEAM_MIN_LEN = 24
SEAM_MIN_RATIO = 6.0


def seam_candidates(comp_doc, max_width=SEAM_MAX_WIDTH, min_len=SEAM_MIN_LEN,
                    min_ratio=SEAM_MIN_RATIO) -> list:
    """从 `components()` 结果里挑细长条（裂缝候选），带轴向与长宽。

    为什么需要：`hot_bbox` 是所有超阈值像素的**总**包围盒，图里任何一个孤立热点都能把它拉满，
    「60px 竖线」的位置感当场失效。连通块 + 形状门槛才扛得住噪点。
    """
    out = []
    for c in (comp_doc or {}).get("components", []):
        w, h = c.get("w", 0), c.get("h", 0)
        long_side, short_side = max(w, h), max(1, min(w, h))
        if short_side > int(max_width) or long_side < int(min_len):
            continue
        if long_side / float(short_side) < float(min_ratio):
            continue
        out.append(dict(c, axis=("v" if h >= w else "h"),
                        len_px=long_side, width_px=short_side))
    return out


def _erode(mask, r: int):
    """4 邻域方形腐蚀 r 次（纯 numpy，避免给 pixlib 引入 cv2）。"""
    m = np.asarray(mask, bool).copy()
    for _ in range(int(max(0, r))):
        p = np.pad(m, 1, constant_values=False)
        m = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return m


def _dilate(mask, r: int):
    m = np.asarray(mask, bool).copy()
    for _ in range(int(max(0, r))):
        p = np.pad(m, 1, constant_values=False)
        m = p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return m


def opening(mask, r: int):
    """形态学开运算：去掉比 r 细的结构（细刺、粘连碎片）。"""
    return _dilate(_erode(mask, r), r)


def attached_fragments(mask, r: int = 3, min_px: int = 16) -> dict:
    """识别**粘在主体上**的细碎片：连通块计数看不见的那一类。

    做法：开运算（半径 r）削掉所有「比 r 细」的结构 → 差值就是细刺/薄片，
    再按 min_px 取连通块。rgb 层看不见「碎片粘主体」的问题（ADR §十九），
    这里给一个能报数的识别口，而不是靠人眼。
    返回 {"n": 块数, "px_total": 像素数, "components": [...]}，全空返回 n=0。
    """
    m = np.asarray(mask, bool)
    if not m.any():
        return {"n": 0, "px_total": 0, "components": []}
    thin = m & ~opening(m, r)
    out = components(thin, min_px=min_px, max_components=8)
    # px_total 只算**过 min_px 的块**：开运算会把矩形四角削掉几个像素，
    # 那是形状伪影不是碎片，不能让它把「无碎片」判成有像素
    out["px_total"] = int(sum(c["px"] for c in out.get("components", [])))
    return out


def frag_share(mask, r: int = 3, min_px: int = 24) -> float | None:
    """细碎片像素占比（分母=掩膜自身）。用于跨图比较：绝对值受画幅/件大小影响，占比不受。

    标定（2026-12-08，640×860 EEVEE）：单件布掩膜干净 ≈0.08–0.12%，撕裂前 0.55%；
    整身含发丝时 2%+ 属噪声（发尾/缎带本来就是细结构）→ 只在**按件掩膜**上使用。
    """
    m = np.asarray(mask, bool)
    if not m.any():
        return None
    return float(attached_fragments(m, r=r, min_px=min_px)["px_total"]) / float(m.sum())
