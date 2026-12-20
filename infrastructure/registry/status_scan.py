#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""infrastructure/registry/status_scan.py — 兼容转发与独立调试壳：唯一实现在 core/status_scan.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
if __name__ == "__main__":
    import runpy as _rc_runpy
    _rc_runpy.run_module("core.status_scan", run_name="__main__")
else:
    from core import status_scan as _impl
    _rc_sys.modules[__name__] = _impl
