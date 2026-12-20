# -*- coding: utf-8 -*-
"""mesh/mesh_topo.py — 兼容转发：网格拓扑并查集唯一实现在 core/mesh_topo.py。"""
from core.mesh_topo import (  # noqa: F401  兼容转发（旧路径）
    component_labels,
    lazy_union_find,
    list_union_find,
    union_find,
)
