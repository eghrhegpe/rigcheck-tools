"""uv_sep.py — UV 岛分离度：拆件之后各件在 [0,1]² 里是不是各占一块。

为什么用它代替「材质数 ≥3」：本线是单图集 + 智能 UV，材质数天生 1（docs/1067）。
「换皮不用整件重做」真正的保障是**每件 UV 互不重叠**，不是材质槽有多少个。

口径：
  把每件的 UV 三角形栅格化到 res×res 的 0/1 图，两两求交。
  重叠格 = 0 → 各件 UV 独立；>0 → 有件共用区域，按件重绘会连坐。
  一件 UV 都没有时**不判**（SKIP），不许把「空集」读成「零重叠」。
"""
import numpy as np

DEFAULT_RES = 256


def raster(tri_uv, res=DEFAULT_RES):
    """tri_uv: (n,3,2) 的 UV 三角形数组 → res×res 的 bool 占位图。"""
    img = np.zeros((res, res), dtype=bool)
    if not len(tri_uv):
        return img
    for t in tri_uv:
        p = np.asarray(t, dtype=np.float64) * (res - 1)
        x0, x1 = int(np.floor(p[:, 0].min())), int(np.ceil(p[:, 0].max()))
        y0, y1 = int(np.floor(p[:, 1].min())), int(np.ceil(p[:, 1].max()))
        if x1 < 0 or y1 < 0 or x0 >= res or y0 >= res:
            continue
        x0, y0 = max(x0, 0), max(y0, 0)
        x1, y1 = min(x1, res - 1), min(y1, res - 1)
        if x1 < x0 or y1 < y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
        px, py = xs.ravel().astype(np.float64), ys.ravel().astype(np.float64)
        a, b, c = p[0], p[1], p[2]
        d = (b[1] - c[1]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[1] - c[1])
        if abs(d) < 1e-12:
            continue
        l1 = ((b[1] - c[1]) * (px - c[0]) + (c[0] - b[0]) * (py - c[1])) / d
        l2 = ((c[1] - a[1]) * (px - c[0]) + (a[0] - c[0]) * (py - c[1])) / d
        l3 = 1.0 - l1 - l2
        inside = (l1 >= -1e-3) & (l2 >= -1e-3) & (l3 >= -1e-3)
        if inside.any():
            img[py[inside].astype(np.int64), px[inside].astype(np.int64)] = True
    return img


def report(uv_parts, res=DEFAULT_RES):
    """uv_parts: {件名: (n,3,2)} → {cells, parts_with_uv, overlap_cells, pairs}。"""
    masks = {}
    for name, tri in uv_parts.items():
        m = raster(tri, res)
        if m.any():
            masks[name] = m
    cells = int(sum(int(m.sum()) for m in masks.values()))
    acc = None
    for m in masks.values():
        acc = m.astype(np.int32) if acc is None else acc + m.astype(np.int32)
    overlap_cells = int((acc > 1).sum()) if acc is not None else 0
    pairs = []
    names = sorted(masks)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            ov = int((masks[names[i]] & masks[names[j]]).sum())
            if ov:
                pairs.append((ov, names[i], names[j]))
    pairs.sort(reverse=True)
    return {"cells": cells, "parts_with_uv": len(masks), "res": res,
            "overlap_cells": overlap_cells, "pairs": pairs[:8], "pairs_total": len(pairs)}


def summarize(rep):
    """一行判词（打印用）。"""
    if not rep or rep["cells"] == 0:
        return "SKIP 无 UV 数据"
    if rep["overlap_cells"] == 0:
        return "OK 各件 UV 独立（%d 件）" % rep["parts_with_uv"]
    return "OVERLAP %d 格被 ≥2 件共用（%d 对）" % (rep["overlap_cells"], rep["pairs_total"])
