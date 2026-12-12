# AI生成
"""seam_index.py — 向量化 UV 缝索引：把缝枚举从「每面 Python 循环」换成一次 sort+gather

**为什么**：`seam_real_probe.seam_pairs` 用 dict of tuple 逐面建边，50k 面资产 ~520ms，
占单件总时长 70%（贴图解码 185ms、打分 4ms）。资产量表一上规模，枚举就是唯一的墙。

**怎么做**：位置键用 `np.unique(axis=0)` 去重；每面 3 条边一次展开成 (n,3) 数组；
边键 `lo*N+hi` 后 lexsort 分组；同 segment（含反向）判定全向量化。

**契约**：输出语义与 legacy 完全一致——同一 3D 边（位置键相同）、两侧 UV 段不同才算缝；
返回两侧 UV 段中点 `(m,4)=(ua,va,ub,vb)`，顺序为 (lo 侧, hi 侧)。数量差异应为 0。
"""
from __future__ import annotations

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

EPS_SEG = 1e-6
CORNERS = (0, 1, 2)


def seam_pairs_fast(verts, faces, uv, max_seams: int | None = None, rng=None, with_faces: bool = False):
    V = np.asarray(verts, dtype=np.float64)
    F = np.asarray(faces, dtype=np.int64)
    UV = np.asarray(uv, dtype=np.float64)
    if len(F) == 0 or len(UV) == 0:
        return np.zeros((0, 4), dtype=np.float32)

    # 1) 位置键：同一空间点共享 pkey
    _, inv = np.unique(np.round(V, 5), axis=0, return_inverse=True)
    inv = inv.reshape(-1)

    # 2) 每面 3 条边，形状 (n,3)
    i0 = F[:, CORNERS]            # (n,3) 起点顶点
    i1 = F[:, (1, 2, 0)]          # (n,3) 终点顶点
    a, b = inv[i0], inv[i1]
    swapped = a > b               # (n,3)
    lo = np.where(swapped, b, a)
    hi = np.where(swapped, a, b)
    # 端点按 (lo,hi) 顺序：swapped 的边把 UV 端点对调
    uv0 = UV[i0]                  # (n,3,2)
    uv1 = UV[i1]
    s_lo = np.where(swapped[:, :, None], uv1, uv0)
    s_hi = np.where(swapped[:, :, None], uv0, uv1)
    fid = np.repeat(np.arange(len(F)), 3)      # 每条边所属的面

    # 3) 展平、去退化边、按 (lo,hi) 分组
    lo, hi = lo.reshape(-1), hi.reshape(-1)
    s_lo, s_hi = s_lo.reshape(-1, 2), s_hi.reshape(-1, 2)
    keep = lo != hi
    lo, hi, s_lo, s_hi, f = lo[keep], hi[keep], s_lo[keep], s_hi[keep], fid[keep]
    order = np.lexsort((hi, lo))
    lo, hi, s_lo, s_hi, f = lo[order], hi[order], s_lo[order], s_hi[order], f[order]

    # 4) 分组，只留长度恰为 2 的（= 两侧各一面）
    newgroup = np.r_[True, (lo[1:] != lo[:-1]) | (hi[1:] != hi[:-1])]
    gid = np.cumsum(newgroup) - 1
    cnt = np.bincount(gid)
    two = np.where(cnt == 2)[0]
    if len(two) == 0:
        return np.zeros((0, 4), dtype=np.float32)
    first = np.searchsorted(gid, two, side="left")
    A0, A1 = s_lo[first], s_hi[first]
    B0, B1 = s_lo[first + 1], s_hi[first + 1]

    # 5) 同 segment（含反向）→ 普通内部边，不是缝
    direct = (np.abs(A0 - B0).max(axis=1) < EPS_SEG) & (np.abs(A1 - B1).max(axis=1) < EPS_SEG)
    rev = (np.abs(A0 - B1).max(axis=1) < EPS_SEG) & (np.abs(A1 - B0).max(axis=1) < EPS_SEG)
    seam = ~(direct | rev)
    A0, A1, B0, B1 = A0[seam], A1[seam], B0[seam], B1[seam]

    m = len(A0)
    pickset = None
    if max_seams and m > max_seams:
        pickset = rng.choice(m, max_seams, replace=False) if rng is not None else np.linspace(0, m - 1, max_seams).astype(int)
        A0, A1, B0, B1 = A0[pickset], A1[pickset], B0[pickset], B1[pickset]

    out = np.empty((len(A0), 4), dtype=np.float32)
    out[:, 0:2] = (A0 + A1) / 2
    out[:, 2:4] = (B0 + B1) / 2
    if with_faces:
        fa, fb = f[first], f[first + 1]
        fa, fb = fa[seam], fb[seam]
        if pickset is not None:
            fa, fb = fa[pickset], fb[pickset]
        return out, fa.astype(np.int64), fb.astype(np.int64)
    return out
