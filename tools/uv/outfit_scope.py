# -*- coding: utf-8 -*-
"""tools/uv/outfit_scope.py — 兼容转发：唯一实现在 core/outfit_scope.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.outfit_scope import (  # noqa: F401  兼容转发（旧路径）
    ALIASES,
    _SUFFIX_RE,
    _TOKEN_RE,
    _names_of,
    _raw_paths,
    _stem,
    _tokens,
    asset_from_outpath,
    build_index,
    classify,
    stamp_source,
    status_index,
    with_outfit,
)
