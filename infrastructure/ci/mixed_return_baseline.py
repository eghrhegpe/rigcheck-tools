# -*- coding: utf-8 -*-
"""规则 31 冻结清单：同函数裸 return 与返回值混用（2026-12-12 首建）。
调用方拿到的可能是 None 也可能是数——修法：统一返回 (ok, value) 或统一返回 None + 读 out 参数。
清单只减不增。"""
from __future__ import annotations

FROZEN = {
    'anim_ik_run.py': 1,
    'anim_ik_walk.py': 1,
    'anim_walkgen.py': 1,
    'bind/bind_attribute_deform.py': 1,
    'infrastructure/docs/docgen.py': 1,
    'infrastructure/registry/fsmemo.py': 1,
    'rig/rig_leg_ledger.py': 1,
    'part_suite.py': 1,
    'pmx_fit.py': 1,
    'rig_view.py': 1,
    'infrastructure/inventory/script_snapshot.py': 1,
    'infrastructure/registry/status_scan.py': 1,
    'infrastructure/registry/status_schema.py': 1,
    'infrastructure/ci/testrun.py': 1,
    'toollint.py': 1,
    'uv_peek.py': 1,
    'viewer/viewer_a11y_check.py': 2,
    'viewer/viewer_serve.py': 2,
}
