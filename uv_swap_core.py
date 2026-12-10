# -*- coding: utf-8 -*-
"""uv_swap_core.py — uv_swap 的纯函数部分（不 import bpy，可在普通 python 下测）

包含：OBJ 读取、Blender→OBJ 坐标换算、面键、UV 空间棋盘、逐面重采样。
Blender 侧的胶水（改 UV 层、存图、开 blend）在 uv_swap_blend.py 里。
"""
import numpy as np


def read_obj(path):
    V, VT, F = [], [], []
    for line in open(path, encoding="utf-8", errors="ignore"):
        if line.startswith("v "):
            V.append([float(x) for x in line.split()[1:4]])
        elif line.startswith("vt "):
            VT.append([float(x) for x in line.split()[1:3]])
        elif line.startswith("f "):
            vs, ts = [], []
            for tok in line.split()[1:]:
                q = tok.split("/")
                vs.append(int(q[0]))
                ts.append(int(q[1]) if len(q) > 1 and q[1] else 0)
            if len(vs) == 3:
                F.append((vs, ts))
    return np.array(V, float), np.array(VT, float), F


def to_obj_space(co):
    """Blender 是 Z-up，导出的 OBJ 是 Y-up：obj = (x, z, -y)。不转这一步，面键一个都对不上。"""
    return (co[0], co[2], -co[1])


def face_key(coords, q):
    return tuple(sorted(tuple(int(round(c / q)) for c in p) for p in coords))


def build_index(V, F, q):
    """面键 -> [(面序号, 该面各角坐标)]"""
    idx = {}
    for fi, (vs, _ts) in enumerate(F):
        coords = [V[v - 1] for v in vs]
        idx.setdefault(face_key(coords, q), []).append((fi, coords))
    return idx


def checker_image(res, cells=8):
    """UV 空间的棋盘 + 四条色带（标 u/v 方向，能看出旋转/翻转）"""
    y, x = np.mgrid[0:res, 0:res]
    u = (x + 0.5) / res
    v = (y + 0.5) / res
    cell = ((u * cells).astype(int) + (v * cells).astype(int)) % 2
    img = np.where(cell[..., None] == 0, np.array([0.85, 0.85, 0.85]), np.array([0.15, 0.15, 0.15]))
    img[u < 0.02] = np.array([1.0, 0.2, 0.2])
    img[u > 0.98] = np.array([0.2, 1.0, 0.2])
    img[v < 0.02] = np.array([0.2, 0.4, 1.0])
    return img.astype(np.float32)


def bake_by_faces(src_uv, dst_uv, src_img, res, pad_iters=3):
    """同一批面在两套 UV 下的逐面重采样：像素的 (a,b) 直接搬到旧 UV 上取样。

    src_uv / dst_uv: (m,3,2)；src_img: (h,w,3)，第 0 行 = v≈0。
    返回 (图像, 覆盖掩码)。
    """
    h, w = src_img.shape[:2]
    out = np.zeros((res, res, 3), np.float32)
    mask = np.zeros((res, res), bool)
    for t_src, t_dst in zip(src_uv, dst_uv):
        x0 = np.floor(t_dst[:, 0].min() * res).astype(int) - 1
        x1 = np.ceil(t_dst[:, 0].max() * res).astype(int) + 1
        y0 = np.floor(t_dst[:, 1].min() * res).astype(int) - 1
        y1 = np.ceil(t_dst[:, 1].max() * res).astype(int) + 1
        x0 = max(x0, 0); y0 = max(y0, 0); x1 = min(x1, res - 1); y1 = min(y1, res - 1)
        if x1 <= x0 or y1 <= y0:
            continue
        xs, ys = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        px = xs / res
        py = ys / res
        (ax, ay), (bx, by), (cx, cy) = t_dst
        d = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(d) < 1e-12:
            continue
        l0 = ((by - cy) * (px - cx) + (cx - bx) * (py - cy)) / d
        l1 = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / d
        l2 = 1.0 - l0 - l1
        inside = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
        if not inside.any():
            continue
        sx = l0 * t_src[0, 0] + l1 * t_src[1, 0] + l2 * t_src[2, 0]
        sy = l0 * t_src[0, 1] + l1 * t_src[1, 1] + l2 * t_src[2, 1]
        fx = np.clip(sx * w - 0.5, 0, w - 1)
        fy = np.clip(sy * h - 0.5, 0, h - 1)
        ix = np.floor(fx).astype(int); iy = np.floor(fy).astype(int)
        tx = fx - ix; ty = fy - iy
        ix1 = np.minimum(ix + 1, w - 1); iy1 = np.minimum(iy + 1, h - 1)
        col = ((1 - tx)[..., None] * (1 - ty)[..., None] * src_img[iy, ix]
               + tx[..., None] * (1 - ty)[..., None] * src_img[iy, ix1]
               + (1 - tx)[..., None] * ty[..., None] * src_img[iy1, ix]
               + tx[..., None] * ty[..., None] * src_img[iy1, ix1])
        gx = xs.astype(int); gy = ys.astype(int)
        out[gy[inside], gx[inside]] = col[inside]
        mask[gy[inside], gx[inside]] = True
    for _ in range(pad_iters):
        acc = out.copy()
        cnt = mask.astype(np.float32)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            acc += np.roll(np.roll(out * mask[..., None], dx, axis=1), dy, axis=0)
            cnt += np.roll(np.roll(mask.astype(np.float32), dx, axis=1), dy, axis=0)
        newly = (~mask) & (cnt > 0)
        out[newly] = acc[newly] / cnt[newly][:, None]
        mask = mask | newly
    return out, mask
