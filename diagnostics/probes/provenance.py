# -*- coding: utf-8 -*-
"""diagnostics/probes/provenance.py — 兼容转发：唯一实现在 infrastructure/registry/provenance.py（2026-12-20 上移）。

旧路径 `from diagnostics.probes import provenance`（toollint.py / tools/gate/skip_audit.py 等）不改，
新代码请 `from infrastructure.registry import provenance`。
"""
from infrastructure.registry.provenance import (  # noqa: F401  兼容转发（旧路径）
    BLOCKING,
    count,
    count_label,
    label,
    probe,
    report,
    strict_rc,
)