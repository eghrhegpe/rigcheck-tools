# -*- coding: utf-8 -*-
"""tools/animation/clip_util.py — 兼容转发：唯一实现在 core/clip_util.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.clip_util import (  # noqa: F401  兼容转发（旧路径）
    DEAD_R,
    WILD_R,
    MIN_BONE_MM,
    BIG_SHARE,
    clip_verdict,
    worst_line,
)
