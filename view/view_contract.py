# -*- coding: utf-8 -*-
"""view/view_contract.py — 兼容转发：唯一实现在 core/view_contract.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.view_contract import (  # noqa: F401  兼容转发（旧路径）
    ALIASES,
    CANONICAL,
    DEFAULT_VIEWS,
    normalize_view,
    normalize_views,
    order,
    parse_views,
    require_pair,
)
