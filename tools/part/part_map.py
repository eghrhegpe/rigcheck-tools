# -*- coding: utf-8 -*-
"""part_map.py — 兼容转发：`_PART` ↔ 角色映射表校验器已下沉 core/part_map.py（2026-12-20）。

旧路径 `from tools.part import part_map` 与 CLI `python3 tools/part/part_map.py check ...` 仍可用；
新代码请 `from core import part_map`。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓根
from core.part_map import *  # noqa: F401,F403  兼容转发（旧路径）
from core.part_map import (  # noqa: F401  被 from-import / CLI 用到的名字显式列出
    ALLOWED_CONF, ALLOWED_ROLES, ALLOWED_SIDES, ATTR, PART_MAP_REV, SCHEMA,
    _runs, check, main, parse_map, read_glb, read_part_attr, resolve_selection, select, validate,
)

if __name__ == "__main__":
    _sys.exit(main())
