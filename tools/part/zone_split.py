# -*- coding: utf-8 -*-
"""tools/part/zone_split.py — 兼容转发：唯一实现已下沉 core/zone_split.py（2026-12-20，解 domain→tools 依赖）。

新代码请直接 `from core import zone_split`；旧路径继续可用（shim 保留 script 入口）。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.zone_split import (  # noqa: E402,F401
    _families, _tok_hit, bone_family, zone_of_vertex, single_shell_selection, main,
)

if __name__ == "__main__":
    import bpy  # noqa: F401  保留「本文件碰 bpy」台账声明（runner=blender_file）；只在直接跑时执行
    from core.zone_split import main as _rc_main
    _rc_sys.exit(_rc_main())
