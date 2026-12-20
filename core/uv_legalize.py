# -*- coding: utf-8 -*-
"""core/uv_legalize.py — UV 合法化/重排料兼容门面。

实现在以下职责子模块中，门面重导出全部公共与既有私有符号，
保持 `tools/uv/uv_legalize.py` 模块别名、既有 monkeypatch 路径与调用方兼容：
  uv_chart_partition  : 合法子 chart 划分、空间二分、拆缝、共享 VT 拆分、整岛回正
  uv_chart_repair     : 单面修复、退化微三角推正、整图非法 chart 预修复
  uv_overlap_audit    : 跨岛重叠扫描、灰区审计、whole atlas/roundtrip 审计
  uv_overlap_relocate : 占用栅格、空闲平移、事务平移与缩放学消解
  uv_atlas_io         : 零 UV 补位、零面积三角、OBJ 写出与回读几何校验
  uv_atlas_pipeline   : xatlas 排料与端到端合法化编排
"""
from core import uv_injectivity as inj

from core.uv_chart_partition import (  # noqa: F401
    _chart_signed_uv_area, mirror_chart_uv, partition_chart_legal, partition_chart_spatial,
    align_vertices_by_vt, split_charts_to_seams, _chart_uv_ids, _chart_uv_references,
    _chart_uv_ownership, split_shared_uv_indices, canonicalize_whole_negative_charts,
)
from core.uv_chart_repair import (  # noqa: F401
    _signed_uv_area_pts, make_positive_face_uv, _NUDGE_DEFAULTS, normalize_nudge_degenerate_params,
    _NudgeState, nudge_degenerate_faces, _REPAIR_ILLEGAL_DEFAULTS, normalize_repair_illegal_params,
    _RepairIllegalState, repair_illegal_charts,
)
from core.uv_overlap_audit import (  # noqa: F401
    _tri_records, find_cross_chart_overlaps, _REPAIR_CROSS_PAIR_LIMIT, _scan_cross_chart_overlaps,
    _scan_pairs, _scan_pairs_dual, subthreshold_overlap_audit, _whole_chart_aggregate,
    _WHOLE_ATLAS_DEFAULTS, normalize_whole_atlas_audit_params, _WholeAtlasState, whole_atlas_audit,
    _within_degenerate, _ROUNDTRIP_DEFAULTS, normalize_roundtrip_audit_params, _RoundtripAuditState,
    roundtrip_audit,
)
from core.uv_overlap_relocate import (  # noqa: F401
    _chart_tris, _pair_overlap, _scale_chart, _chart_repair_target,
    _chart_bbox_from_ids, _chart_collides_all, _raster_occupancy, _find_free_shifts,
    _chart_bboxes, _verified_chart_translation, relocate_uv_chart_transaction, relocate_cross_uv_overlaps,
    resolve_cross_uv_overlaps,
)
from core.uv_atlas_io import (  # noqa: F401
    find_zero_uv_faces, fill_zero_uv_faces, fill_zero_uv_faces_free, find_zero_area_triangles,
    append_zero_area_triangles, write_uv_obj, _load_geometry_for_align, write_uv_obj_preserving,
    _same_geometry,
)
from core.uv_atlas_pipeline import (  # noqa: F401
    xatlas_pack_existing, _LEGALIZE_ATLAS_DEFAULTS, normalize_legalize_atlas_params, legalize_atlas_pipeline,
)

# 兼容入口：严格合法判定单源在 uv_injectivity。
exact_legal = inj.exact_legal
