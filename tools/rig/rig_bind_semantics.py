# -*- coding: utf-8 -*-
"""tools/rig/rig_bind_semantics.py — 兼容转发：唯一实现在 core/rig_bind_semantics.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.rig_bind_semantics import (  # noqa: F401  兼容转发（旧路径）
    Bone,
    _FAMILY,
    legacy_family,
    _ALIASES,
    _CHAINS,
    _PAIRED,
    _parts,
    inspect,
    part_side,
    spine_chain,
    small_piece_region,
    expand,
)
