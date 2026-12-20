# -*- coding: utf-8 -*-
"""diagnostics/probes/viewing_conditions.py — 兼容转发：唯一实现在 core/viewing_conditions.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.viewing_conditions import (  # noqa: F401  兼容转发（旧路径）
    CONFIG,
    USAGE_CONFIG,
    USAGES,
    DEFAULT_HEIGHT_M,
    DEFAULT_PRESET,
    load,
    load_usage,
    usage_for,
    can_downgrade,
    px_per_m,
    required_texel,
    density,
    _verdict,
    plan,
)
