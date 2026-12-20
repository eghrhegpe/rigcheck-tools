# -*- coding: utf-8 -*-
"""tools/asset/ref_audit.py — 兼容转发：唯一实现已下沉 core/ref_audit.py（2026-12-20，解 domain→tools 依赖）。

新代码请直接 `from core import ref_audit`；旧路径继续可用（shim 保留 script 入口）。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.ref_audit import (  # noqa: E402,F401
    slots,
    ART, ART_OLD, VIEW, VIEW_OLD, SHEET, PARTS, EXTRA, POOL, NON_INPUT, KNOWN_SUBDIRS,
    IMG_EXT, _imgs, _dirs, is_outfit, _refs, _views_of, _art_of, audit_ref, audit_asset,
    rename_plan, main,
)

if __name__ == "__main__":
    from pathlib import Path as _rc_Path
    from core import ref_audit as _rc_mod
    _rc_mod.ensure_utf8_stdio()
    _rc_argv = [a for a in _rc_sys.argv[1:] if not a.startswith("-")]
    _rc_out = ""
    if "--json" in _rc_sys.argv:
        _rc_out = _rc_sys.argv[_rc_sys.argv.index("--json") + 1]
        _rc_argv = [a for a in _rc_argv if a != _rc_out]
    _rc_sys.exit(_rc_mod.main(_rc_Path(_rc_argv[0] if _rc_argv else "."), _rc_out, "--plan" in _rc_sys.argv))
