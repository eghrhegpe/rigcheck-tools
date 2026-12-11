"""b1probe.mask — 虹膜颜色掩膜与它的两个阈值。

合并前 `atlas.iris_mask` 与 `metrics.iris_mask` 是同一段代码，只有暗部上限不同：
atlas 用 **0.70**（`repack.py` 也走它），metrics 用 **0.60**。同一包里两个活着的阈值，
是漂移还是有意，代码本身说不出来 —— 所以这里把两档都命名成常量，调用方显式传，
差异留在调用点上看，而不是藏在两份函数体里。
"""
from __future__ import annotations

import numpy as np

V_MAX_ATLAS = 0.70
V_MAX_METRICS = 0.60


def iris_mask(rgb, v_max=V_MAX_ATLAS):
    """蓝紫虹膜掩膜：B 明显高于 R/G（各 +0.03）且整体不亮于 `v_max`。"""
    a = np.asarray(rgb, dtype=np.float32)
    if a.max() > 1.0:
        a = a / 255.0
    return ((a[:, :, 2] > a[:, :, 0] + 0.03)
            & (a[:, :, 2] > a[:, :, 1] + 0.03)
            & (a.max(axis=2) < v_max))
