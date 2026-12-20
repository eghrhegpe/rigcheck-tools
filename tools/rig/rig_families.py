# -*- coding: utf-8 -*-
"""rig_families.py — 兼容转发：骨族分类/判据已下沉 core/rig_families.py（2026-12-20）。

旧路径 `from tools.rig.rig_families import ...` 与同目录裸名 `from rig_families import ...` 仍可用。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓根
from core.rig_families import *  # noqa: F401,F403  兼容转发（旧路径）
from core.rig_families import (  # noqa: F401  显式列出被 from-import 过的名字
    CORE, FAMILIES, RIG_FAMILIES_REV, TOO_DOMINANT_PCT, _PREFIX, _suffix,
    classify_all, family_of, verdict,
)
