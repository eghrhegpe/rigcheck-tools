# -*- coding: utf-8 -*-
"""tools/part/palette_util.py — 兼容转发：唯一实现在 core/palette_util.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
from core.palette_util import (  # noqa: F401  兼容转发（旧路径）
    DEFAULT_RGB,
    GOLDEN,
    PALETTE_REV,
    _candidates,
    _hue,
    _q8,
    _vdc,
    auto_palette,
    hsv2rgb,
    legend_layout,
)
