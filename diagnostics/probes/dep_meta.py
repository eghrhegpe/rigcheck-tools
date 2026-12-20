# -*- coding: utf-8 -*-
"""diagnostics/probes/dep_meta.py — 兼容转发：唯一实现在 core/dep_meta.py（2026-12-20 下沉 core）。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.dep_meta import (  # noqa: F401  兼容转发（旧路径）
    FAIL, LEGACY, META_SUFFIX, PASS, SAMPLE_KEYS, SCHEMA_VERSION, SHA_RE, STAT_KEYS, UNITS,
    _bad_sha, _check_sample, _check_stat, build_meta, bytes_digest, dumps_rows, inspect_pair,
    meta_path_for, read_json, rest_and_edge_hashes, sha256_file, text_digest, write_dep, write_json,
)