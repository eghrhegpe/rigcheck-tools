# -*- coding: utf-8 -*-
"""tools/part/target_pick.py — 兼容转发：唯一实现在 core/target_pick.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.target_pick import (  # noqa: F401  兼容转发（旧路径）
    DEFAULT_ROOT,
    ENV_ROOT,
    PROFILES,
    find_root,
    _status_candidates,
    _has_status,
    _status_path,
    load,
    _outfits,
    _parts,
    _gen_per_outfit,
    pick,
    explain,
)
