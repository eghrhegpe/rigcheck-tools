# -*- coding: utf-8 -*-
"""tools/viewer/shot_root.py — 兼容转发与 CLI 壳：唯一实现在 core/shot_root.py。

旧模块路径直接别名到 core.shot_root（同一模块对象），保证既有调用方对
`shot_root.CURRENT_EPOCH` 等模块级状态的读写对核心实现生效。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
from core import shot_root as _impl  # noqa: E402
_rc_sys.modules[__name__] = _impl

if __name__ == "__main__":
    _args = _impl.build_parser().parse_args()
    raise SystemExit(_args.func(_args))
