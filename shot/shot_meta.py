# -*- coding: utf-8 -*-
"""shot/shot_meta.py — 兼容转发：唯一实现在 core/shot_meta.py（2026-12-20 下沉 core）。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.shot_meta import (  # noqa: F401  兼容转发（旧路径）
    SEP, _sha256_of, footer, meta_fields, meta_line, sha8, when_string,
)