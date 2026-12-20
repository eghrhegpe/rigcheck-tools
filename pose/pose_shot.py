# -*- coding: utf-8 -*-
"""pose/pose_shot.py — 兼容别名：唯一实现在 core/pose_shot.py。"""
import importlib as _rc_importlib
import os as _rc_os
import sys as _rc_sys

_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)

from paths_hash import TOOL_REPO_ROOT  # noqa: E402
_target = _rc_importlib.import_module("core.pose_shot")
if __name__ != "__main__":
    _rc_sys.modules[__name__] = _target

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "pose_shot.py"), run_name="__main__")
