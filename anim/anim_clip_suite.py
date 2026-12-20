# -*- coding: utf-8 -*-
"""anim/anim_clip_suite.py — 兼容转发与 Blender CLI 壳：唯一实现在 core/anim_clip_suite.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
if __name__ == "__main__":
    from core.anim_clip_suite import main
    main()
else:
    from core import anim_clip_suite as _impl
    _rc_sys.modules[__name__] = _impl
