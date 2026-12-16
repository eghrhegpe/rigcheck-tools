# -*- coding: utf-8 -*-
"""heat_palette.py — 位移热力的色标函数（唯一实现）。

为什么单独一个模块：色标公式原来内嵌在 `bind/bind_views.py:_paint_heat` 里（要 import bpy），
出图例的脚本是纯 PIL/numpy，import 不到。两边各写一份就会**着色和图例不同源**，
而 docs/1003 §550 记的正是这个缺口（「拼图底部加色标条」当时退回终端 HEAT 行）。
一旦图例和热力图不同源，图例就是假证据。

口径（与 `_paint_heat` 完全一致，逐字节可对）：
    R = clip(2t)              上半段起
    G = clip(1 - |t-0.45|*2.2) 中段（t≈0.45 最亮）
    B = clip(1 - 2t)          前半段
"""
from __future__ import annotations

import numpy as np


def heat_color(t) -> np.ndarray:
    """t∈[0,1] → (N,3) float RGB，值域 [0,1]。t 可为标量或数组。"""
    t = np.clip(np.asarray(t, dtype=np.float64), 0.0, 1.0)
    r = np.clip(t * 2.0, 0, 1)
    g = np.clip(1.0 - np.abs(t - 0.45) * 2.2, 0, 1)
    b = np.clip(1.0 - t * 2.0, 0, 1)
    return np.stack([r, g, b], axis=-1)


def heat_color_rgba(t) -> np.ndarray:
    """(N,4)，alpha=1，直接喂 color_attributes.foreach_set。"""
    c = heat_color(t)
    a = np.ones((c.shape[0], 1), dtype=np.float64)
    return np.concatenate([c, a], axis=1)
