# -*- coding: utf-8 -*-
"""tools/geometry/saliency.py — 兼容转发：唯一实现在 core/saliency.py。"""
from core.saliency import (  # noqa: F401  兼容转发（旧路径）
    PROM_MIN,
    DEPTH_FRAC,
    SEED_BAND,
    RINGS,
    build_adj,
    field,
    seeds_by_component,
    local_maxima,
    dedupe_points,
    ring_mask,
    classify_edges,
)
