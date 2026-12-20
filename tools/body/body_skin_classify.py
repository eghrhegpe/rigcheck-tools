# -*- coding: utf-8 -*-
"""tools/body/body_skin_classify.py — 兼容转发：唯一实现在 core/body_skin_classify.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.body_skin_classify import (  # noqa: F401  兼容转发（旧路径）
    SKIN_MIN_R,
    SKIN_MIN_RG,
    SKIN_MIN_MX,
    SKIN_MIN_SAT,
    CLUSTER_CELL,
    STRIP_MIN_FACES,
    STRIP_MAX_FACES,
    STRIP_Z,
    is_skin,
    sample,
    cluster,
    strip_axis,
    profile,
    wrist_t,
    arm_strips,
    blob_points,
)
