# -*- coding: utf-8 -*-
"""tools/part/part_roles.py — 兼容转发：唯一实现在 core/part_roles.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
from core import part_roles as _impl  # noqa: E402
_rc_sys.modules[__name__] = _impl
