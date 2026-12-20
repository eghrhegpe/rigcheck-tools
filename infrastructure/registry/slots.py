# -*- coding: utf-8 -*-
"""infrastructure/registry/slots.py — 兼容转发：唯一实现在 core/slots.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.slots import (  # noqa: F401  兼容转发（旧路径）
    DELIVER,
    DELIVER_CANON,
    GEN_SRC,
    REF,
    ARTBOOK,
    POOL,
    REF_MARKERS,
    WORKDIR,
    is_deliver,
    is_deliver_dir,
    is_deliver_ptr,
    deliver_line,
    is_gen_src,
    deliver_subdirs,
)
