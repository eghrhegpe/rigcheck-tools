# -*- coding: utf-8 -*-
"""core/glb_tex.py — GLB 场景 baseColorTexture → float32 数组（唯一实现）

从 trimesh 风格的 GLB 场景对象取 baseColorTexture 贴图为 (H, W, 3) float32、范围 0–1 的数组。
`max_side>0` 时按 JPEG draft 直接低分辨率解码（省内存/时间，但会改读数，见下）。

规模事实：8K JPEG 全解码 3.8s、峰值 float32 805MB；draft 到 2048 只需 0.23s。
**注意**：`draft()` 就地改 trimesh 共享的那张 PIL 图（不可逆），所以同一进程内
同一 GLB 不要先按 2048 读、再按原生读——第二次拿到的是 2048。
但降采样会改读数（8K 全 vs 2048：τ 1.31e-3→3.92e-3、一致率 .62→.55），
所以默认保持原生分辨率，只在显式 --max-tex 时降。

来历：2026-12-20 从 seam/seam_real_probe.py `_tex` 原样下沉（tex_structure_probe 与
seam_real_probe 共用，seam_real_probe 里保留 `_tex` 旧名 re-export）。
"""
from __future__ import annotations

import numpy as np


def texture_array(g, max_side: int = 0) -> np.ndarray | None:
    """取 baseColorTexture 成 float 数组。max_side>0 时按 JPEG draft 直接低分辨率解码。"""
    from PIL import Image as _Im
    mat = getattr(g.visual, "material", None)
    for attr in ("image", "baseColorTexture"):
        img = getattr(mat, attr, None) if mat is not None else None
        if img is None:
            continue
        if max_side and isinstance(img, _Im.Image) and max(img.size) > max_side:
            try:
                img.draft("RGB", (max_side, max_side))
            except (ValueError, AttributeError, RuntimeError):
                pass  # draft 不支持时靠下一行的 resize 兜底
            if max(img.size) > max_side:
                img = img.resize((max_side, max_side), _Im.BILINEAR)
        return np.asarray(img.convert("RGB"), dtype=np.float32) / 255.0
    return None