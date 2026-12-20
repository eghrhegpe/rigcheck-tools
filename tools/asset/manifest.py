# -*- coding: utf-8 -*-
"""tools/asset/manifest.py — 兼容转发与 CLI 壳：唯一实现在 core/manifest.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    from core.manifest import main
    raise SystemExit(main())
from core import manifest as _impl  # noqa: E402
_rc_sys.modules[__name__] = _impl
