# -*- coding: utf-8 -*-
"""pose/pose_roundtrip.py — 兼容转发：唯一实现在 core/pose_roundtrip.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.pose_roundtrip import pose_roundtrip_glb, skin_meshes  # noqa: F401  兼容转发（旧路径）
