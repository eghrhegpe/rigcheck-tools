# -*- coding: utf-8 -*-
"""tools/rig/rig_health.py — 兼容转发：唯一实现在 core/rig_health.py。"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_os.path.dirname(_rc_os.path.abspath(__file__)), _rc_ROOT):
    if _rc_p in _rc_sys.path:
        _rc_sys.path.remove(_rc_p)
    _rc_sys.path.insert(0, _rc_p)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from core.rig_health import (  # noqa: F401  兼容转发（旧路径）
    FK_PROP_RE,
    _fk_owners,
    find_fk_switches,
    force_fk,
    force_ik,
    is_fk_prop,
    restore_fk,
    settle,
    INF_MAX,
    SUM_TOL,
    VOL_DROP,
    MASK_DIFF,
    weights_stats,
    volume_ratio,
    spread_ratio,
    health_issues,
    mask_diff,
    silhouette_grid,
    region_box,
    AUX_GROUP_PREFIXES,
    SECONDARY_RE,
    CONTROL_NAME_RE,
    is_aux_group,
    is_secondary_name,
    is_control_name,
    mesh_weights,
    scan,
    scan_all,
    limb_points,
    posed_points,
    silhouette_compare,
    CAPABILITY_PREFIXES,
    classify_orphans,
    activity_probe,
    IK_SAMPLE_STEP,
    _ik_chains,
    ik_reach_check,
    follow_probe,
    rigid_follow_probe,
)
