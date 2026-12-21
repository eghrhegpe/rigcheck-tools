# -*- coding: utf-8 -*-
"""tools/viewer/cdp_harness.py — 兼容转发：唯一实现在 core/cdp_harness.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from core.cdp_harness import (  # noqa: F401  兼容转发（旧路径）
    HERE,
    VIEWER_SERVE_SCRIPT,
    REPO,
    _BROWSER_ENVS,
    _BROWSER_NAMES,
    _BROWSER_PATHS,
    browser_candidates,
    find_browser,
    EDGE,
    browser_died_message,
    _gl_flags,
    _no_gl,
    _spawn_and_wait,
    VIEWPORT_ENV,
    DEFAULT_VIEWPORT,
    parse_viewport,
    http_json,
    free_port,
    wait_http,
    Cdp,
    cdp_session,
)


import core.cdp_harness as _cdp_impl  # noqa: E402

# 兼容旧路径单测 patch 本模块 http_json：用单行转发而不是 def/class，保持薄壳可识别。
wait_http = lambda url, pred, limit, *, exited=None: _cdp_impl.wait_http(  # noqa: E731
    url, pred, limit, exited=exited, http_get=http_json)
