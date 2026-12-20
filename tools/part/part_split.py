# -*- coding: utf-8 -*-
"""tools/part/part_split.py — 兼容转发与 Blender CLI 壳：唯一实现在 core/part_split.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
try:  # Blender 宿主声明与实现对齐（run.py 以 blender -b 启动本 CLI 壳）
    import bpy  # noqa: F401,E402
except Exception:  # noqa: BLE001  非 Blender 单测导入
    bpy = None
from core import part_split as _impl  # noqa: E402
for _k, _v in vars(_impl).items():
    if not _k.startswith("__"):
        globals()[_k] = _v
from core.part_split import main  # noqa: E402,F401

if __name__ == "__main__":
    raise SystemExit(main())
