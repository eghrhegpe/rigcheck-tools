# -*- coding: utf-8 -*-
"""规则 26 的冻结清单：`open()` 不在 `with` 里，**按文件计数**（2026-12-12 首建）。

为什么冻结而不是一次改完：全仓 407 处 `open(p).read()` 一行流（§二十四 第二轮实测），
参考仓 0 处。硬红会一次性红 407 条 ⇒ 修不动 ⇒ 所有人学会 SKIP_PRECOMMIT，比没有更坏。
只拦增量：新文件、或某文件超出这里的计数 → 红；某文件降下来 → 提示收紧（shrunk）。

改法：`with open(...) as fh:` / `Path(x).read_text()` / `Path(x).write_text(s)`。
清单只减不增。
"""
from __future__ import annotations

FROZEN = {
    'bind/bind_prebind_check.py': 1,
    'diagnostics/probes/bleed_diag.py': 1,
    'diagnostics/probes/obj_scan.py': 1,
    'glb/glb_motion_probe.py': 1,
    'head/head_align_apply.py': 1,
    'infrastructure/docs/claim_ledger.py': 1,
    'shell/shell_key.py': 1,
    'skirt/skirt_ring_bind.py': 1,
    'skirt/skirt_rule_eval.py': 1,
    'tools/uv/atlas_batch.py': 1,
    'tools/uv/xatlas_quad.py': 1,
    'uv/uv_atlas_match.py': 1,
    'uv/uv_chart_shape.py': 1,
    'uv/uv_from_2kpbr.py': 1,
    'uv/uv_regen.py': 1,
    'uv/uv_swap_core.py': 1,
    'viewer/viewer_serve.py': 1,
}
