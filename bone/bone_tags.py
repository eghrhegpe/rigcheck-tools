# -*- coding: utf-8 -*-
"""bone/bone_tags.py — 兼容转发：唯一实现在 core/bone_tags.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.bone_tags import (  # noqa: F401  兼容转发（旧路径）
    load,
    built_tags,
    exempt_prefixes,
    seg_hit_radius,
)
