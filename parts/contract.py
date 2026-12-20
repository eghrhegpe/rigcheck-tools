# -*- coding: utf-8 -*-
"""parts/contract.py — 兼容别名：唯一实现在 core/parts/contract.py。"""
import importlib as _rc_importlib
import os as _rc_os
import sys as _rc_sys

_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
_target = _rc_importlib.import_module("core.parts.contract")
if __name__ != "__main__":
    _rc_sys.modules[__name__] = _target
