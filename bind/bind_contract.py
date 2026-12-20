# -*- coding: utf-8 -*-
"""bind/bind_contract.py — 兼容转发与 CLI 壳：唯一实现在 core/bind_contract.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
if __name__ == "__main__":
    from core.bind_contract import main
    raise SystemExit(main())
from core import bind_contract as _impl  # noqa: E402
_rc_sys.modules[__name__] = _impl
