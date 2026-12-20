# -*- coding: utf-8 -*-
"""sidecar_contract.py — 兼容转发：pose_sidecar 归一化已下沉 core/sidecar_contract.py（2026-12-20）。

旧路径 `from tools.gate import sidecar_contract` 仍可用；新代码请 `from core import sidecar_contract`。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓根
from core.sidecar_contract import *  # noqa: F401,F403  兼容转发（旧路径）
from core.sidecar_contract import (  # noqa: F401  显式列出被 from-import 过的名字
    _AXIS, axis_vec, front_source_kind, normalize_cams, normalize_front_dir,
)
