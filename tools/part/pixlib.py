# -*- coding: utf-8 -*-
"""tools/part/pixlib.py — 兼容转发：唯一实现在 core/pixlib.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.pixlib import (  # noqa: F401  兼容转发（旧路径）
    bbox,
    bbox_delta,
    iou_geom,
    iou_fg,
    components,
    SEAM_MAX_WIDTH,
    SEAM_MIN_LEN,
    SEAM_MIN_RATIO,
    seam_candidates,
    _erode,
    _dilate,
    opening,
    attached_fragments,
    frag_share,
)
