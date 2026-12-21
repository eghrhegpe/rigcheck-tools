# -*- coding: utf-8 -*-
"""infrastructure/registry/blender_path.py — 兼容转发：唯一实现在 core/blender_path.py。"""
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.blender_path import (  # noqa: F401  兼容转发（旧路径）
    MIN_ASSET_VERSION,
    NO_SYSTEM_ENV,
    WORKSPACE_RUNTIME_DIR,
    _DEV_PATTERNS,
    _ENV,
    _OPT_PATTERNS,
    _OPT_ROOTS,
    _OTHER,
    _TOOL_ROOT,
    _WIN_ROOTS,
    _WORKSPACE,
    _auto_cands,
    _dev_cands,
    _dir_version,
    _opt_cands,
    _probe_version,
    _ver_key,
    _workspace_cands,
    asset_runtime,
    auto_discovery_disabled,
    blender_argv,
    bundled_python,
    find,
    find_blender,
    require,
    try_find,
)


if __name__ == "__main__":
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    print(try_find() or "")
