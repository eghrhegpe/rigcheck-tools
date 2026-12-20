# -*- coding: utf-8 -*-
"""tools/geometry/limb_geom.py — 兼容转发：唯一实现在 core/limb_geom.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
from core.limb_geom import (  # noqa: F401  兼容转发（旧路径）
    FOCUS,
    LIMB_STEMS,
    _rc_ROOT as _CORE_ROOT,
    bare,
    bary_grid,
    dominant_seg_dist,
    frame_scale,
    heat,
    project,
    seg_dist,
    side_of,
    split_bone,
)
