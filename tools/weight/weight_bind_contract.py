# -*- coding: utf-8 -*-
"""tools/weight/weight_bind_contract.py — 兼容转发：唯一实现在 core/weight_bind_contract.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.weight_bind_contract import (  # noqa: F401  兼容转发（旧路径）
    WEIGHT_MAX_INFLUENCES,
    Counter,
    audit,
    constrain,
    fsum,
    isfinite,
    mesh_plan,
    trace_part,
)