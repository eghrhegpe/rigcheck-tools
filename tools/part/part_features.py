# -*- coding: utf-8 -*-
"""tools/part/part_features.py — 兼容转发与 Blender CLI 壳：唯一实现在 core/part_features.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
try:  # Blender 宿主声明与实现对齐
    import bpy  # noqa: F401
except Exception:  # noqa: BLE001
    bpy = None
from core import part_features as _impl  # noqa: E402
_rc_sys.modules[__name__] = _impl
from core.part_features import main  # noqa: E402,F401

if __name__ == "__main__":
    raise SystemExit(main())
