# -*- coding: utf-8 -*-
"""tools/uv/uv_obj_io.py — 兼容转发：唯一实现在 core/uv_obj_io.py。"""
from core.uv_obj_io import (  # noqa: F401  兼容转发（旧路径）
    _tri_raw,
    _poly_raw,
    contract_tri_corners,
    contract_tri_1based,
    contract_tri_arrays,
    contract_poly_corners,
    contract_poly_arrays,
    contract_uv_corners,
    contract_vt_polygons,
)
