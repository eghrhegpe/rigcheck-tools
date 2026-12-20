# -*- coding: utf-8 -*-
"""tools/viewer/sheet_usage.py — 兼容转发：唯一实现在 core/sheet_usage.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.sheet_usage import (  # noqa: F401  兼容转发（旧路径）
    read_jsonl,
    write_json,
    reports_root,
    usage_path,
    DEFAULT,
    load,
    summarize,
    main,
)

if __name__ == "__main__":
    import runpy
    runpy.run_path(str(TOOL_REPO_ROOT / "core" / "sheet_usage.py"), run_name="__main__")
