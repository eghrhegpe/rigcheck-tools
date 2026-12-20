# -*- coding: utf-8 -*-
"""tools/viewer/schema_constants.py — 兼容转发：唯一实现在 core/schema_constants.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.schema_constants import (  # noqa: F401  兼容转发（旧路径）
    VIEW_EVIDENCE_SCHEMA,
    SHOT_MANIFEST_SCHEMA,
    CONTACT_INDEX_SCHEMA,
    FAMILY_SCHEMA,
    SELFCHECK_SCHEMA,
    VRT_INDEX_SCHEMA,
    RENDER_MANIFEST_SCHEMA_REV,
)
