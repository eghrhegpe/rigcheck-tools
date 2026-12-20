# -*- coding: utf-8 -*-
"""skirt/skirt_follow.py — 兼容转发：唯一实现已下沉 core/skirt_follow.py（2026-12-20，解 domain→skirt 依赖）。

族内旧调用点仍可 `from skirt.skirt_follow import ...`；新代码请直接 `from core import skirt_follow`。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.skirt_follow import (  # noqa: E402,F401
    DEFAULT_PARAMS, params_of, config_id, _columns, _travel_dir, _world_delta, apply,
)
