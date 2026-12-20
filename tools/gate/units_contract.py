# -*- coding: utf-8 -*-
"""tools/gate/units_contract.py — 兼容转发：唯一实现在 core/units_contract.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT not in _rc_sys.path:
    _rc_sys.path.insert(0, _rc_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.units_contract import (  # noqa: F401  兼容转发（旧路径）
    HEIGHT_REF,
    SOLE_REF,
    VER,
    WAIST_FRAC,
    Landmarks,
    _math_selftest,
    _rc_ROOT as _CORE_ROOT,
    abs_to_frac,
    audit,
    check_height,
    frac_to_abs,
    repo_py_paths,
    sweep,
    waist_z,
)


if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "units_contract.py"),
                   run_name="__main__")
