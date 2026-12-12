# -*- coding: utf-8 -*-
"""fuzz_census 的冻结清单：畸形参数（`@@@` 不存在的路径）下抛 traceback / 超时的脚本。

2026-12-12 首测：167 个「非 bpy + argparse」脚本里 22 个（13.1%）。
性质：用户把路径写错（或复制漏了引号），看到的是一整屏 traceback 而不是「用法 + rc=2」。
修法（逐个）：`argparse` 之后、第一次 `Path()/open()/read_json()` 之前做

    p = Path(a.src)
    if not p.exists():
        print(f"× 输入不存在：{p}", file=sys.stderr)
        return 2

清单只减不增；`python _rigcheck/fuzz_census.py --check` 会拿它比对。
"""
from __future__ import annotations

FROZEN = {
    'claim_scope',
    'comment_prune_py',
    'critique_log',
    'defect_inv',
    'deform_edge_forensics',
    'eye_ruler',
    'gen_into_outfit',
    'glb_anim_peek',
    'head_ratio',
    'repack_scale_probe',
    'seam_zones',
    'shell_method_assign',
    'suspect_render',
    'uv_chart_shape',
    'uv_diag_viz',
    'uv_regen',
    'uv_seam_metrics',
    'uv_topology',
    'verdictify',
    'vrm_node_audit',
    'weight_hist_probe',
    'xatlas_pack',
}
