# -*- coding: utf-8 -*-
"""规则 31 冻结清单：同函数裸 return 与返回值混用（2026-12-12 首建）。
调用方拿到的可能是 None 也可能是数——修法：统一返回 (ok, value) 或统一返回 None + 读 out 参数。
清单只减不增。"""
from __future__ import annotations

FROZEN = {
    'infrastructure/registry/status_schema.py': 1,
    'tools/rig/rig_view.py': 1,
    'tools/viewer/viewer_a11y_check.py': 1,
    'tools/viewer/viewer_serve.py': 1,
}
