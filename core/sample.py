# -*- coding: utf-8 -*-
"""纹理采样原语（全仓唯一实现）。

`bilinear(tex, u, v)`：按 UV 双线性采样 **float 图**（tex 形状 (H,W) 或 (H,W,C)），
v 轴向上（v=0 在底边，与 Blender UV 一致），x/y 都 clamp 到 [0, size-1.001] 以免
`x0+1` 越界。两个探针（content_energy / rebake）原来各抄一份，逐字相同。
"""
import numpy as _np


def bilinear(tex, u, v):
    x = _np.clip(u * tex.shape[1] - 0.5, 0, tex.shape[1] - 1.001)
    y = _np.clip((1 - v) * tex.shape[0] - 0.5, 0, tex.shape[0] - 1.001)
    x0 = _np.floor(x).astype(int)
    y0 = _np.floor(y).astype(int)
    fx = (x - x0)[:, None]
    fy = (y - y0)[:, None]
    return (tex[y0, x0] * ((1 - fx) * (1 - fy)) + tex[y0, x0 + 1] * (fx * (1 - fy))
            + tex[y0 + 1, x0] * ((1 - fx) * fy) + tex[y0 + 1, x0 + 1] * (fx * fy))
