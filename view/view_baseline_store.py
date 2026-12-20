# -*- coding: utf-8 -*-
"""view/view_baseline_store.py — 兼容转发与 CLI 壳：唯一实现在 core/view_baseline_store.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
from core import view_baseline_store as _impl  # noqa: E402
if __name__ != "__main__":
    _rc_sys.modules[__name__] = _impl
else:
    from core.view_baseline_store import main  # noqa: E402
    raise SystemExit(main())
