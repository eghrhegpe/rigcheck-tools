# -*- coding: utf-8 -*-
"""diagnostics/probes/img_probe.py — 兼容转发：唯一实现在 core/img_probe.py。"""
from __future__ import annotations
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

from core.img_probe import (  # noqa: F401
    assert_framed,
    assert_not_blank,
    assert_sequence_samples,
    blank_cover,
    coverage,
    foreground_mask,
    framed,
)
