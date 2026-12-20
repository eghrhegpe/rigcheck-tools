# -*- coding: utf-8 -*-
"""pose/pose_prims.py — 兼容转发：唯一实现在 core/pose_prims.py。"""
from core.pose_prims import (  # noqa: F401  兼容转发（旧路径）
    BASE,
    CONTROL,
    HAIR,
    SKIN,
    _ROLE_CLASS,
    _clear,
    _co,
    _edges,
    _flush,
    _pose2,
    _pose2_xyz,
    flush_view,
    klass,
    set_role_classes,
    set_tpose,
    tpose_base,
)
