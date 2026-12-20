# -*- coding: utf-8 -*-
"""tools/uv/uv_overlap.py — 兼容转发：唯一实现在 core/uv_overlap.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.uv_overlap import (  # noqa: F401  兼容转发（旧路径）
    load,
    acc_rows,
    world_mats,
    mat_mul,
    xform,
    collect_tris,
    tri_area2,
    overlap_area,
    _line_hit,
    clip_area,
    clip_prep,
    clip_area_pre,
    aabb_candidate_pairs,
    MAX_TRIS,
    probe,
    selftest,
    verdict,
    main,
)
