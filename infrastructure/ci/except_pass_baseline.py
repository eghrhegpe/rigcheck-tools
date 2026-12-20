# -*- coding: utf-8 -*-
"""规则 28 冻结清单：`except …: pass`（2026-12-12 首建，97 处 / 56 文件，根级口径）。

为什么算缺陷：它把"崩掉的分支"变成"看起来跑完了"。与 silent-broad-except 的区别是
那条抓「宽 except + 返回空」，这条抓「窄类型 + 完全不动」——`except (AttributeError, TypeError): pass`
一样能让读数照旧 PASS。修法三种：①收窄到具体异常 + 打日志；②`except ...: continue` 并注明跳过原因；
③真不需要就删 try。清单只减不增。
"""
from __future__ import annotations

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import REPORT_BACKUP_MANIFEST_REL, REPORT_CRITERIA_AUDIT_REL  # noqa: E402

FROZEN = {
    'core/anim_action_eval.py': 6,
    'anim/anim_cycle_test.py': 1,
    'anim/anim_playback_fixture.py': 1,
    'bind/bind_flow_support.py': 4,
    'bind/bind_gate.py': 1,
    'bind/bind_priority.py': 1,
    'bone/bone_align_audit.py': 1,
    'bone/bone_trim.py': 1,
    'bone/bone_views.py': 1,
    'chain/chain_prune.py': 1,
    'deliver/deliver_shots.py': 1,
    'tools/glb/glb_skin_remap.py': 2,
    'hair/hair_motion_shot.py': 1,
    'infrastructure/ci/gate_cache.py': 1,
    'infrastructure/ci/precommit_paths.py': 2,
    'infrastructure/ci/repo_hygiene.py': 1,
    'infrastructure/docs/docgen.py': 1,
    'infrastructure/inventory/script_audit.py': 1,
    'infrastructure/lint/dupfunc_scan.py': 1,
    'infrastructure/registry/status_scan.py': 1,
    REPORT_BACKUP_MANIFEST_REL: 1,
    REPORT_CRITERIA_AUDIT_REL: 4,
    'infrastructure/reports/critique_log.py': 1,
    'mesh/mesh_figure.py': 1,
    'normalize/normalize_asset_paths.py': 1,
    'pose/pose_stress_shot.py': 1,
    'proc_io.py': 1,
    'ref/ref_overlay.py': 2,
    'tools/rig/rig_add_island_bones.py': 1,
    'tools/rig/rig_leg_halo.py': 1,
    'tools/rig/rig_neck_ramp.py': 1,
    'tools/rig/rig_smart_fingers.py': 1,
    'run.py': 4,
    'seam/seam_real_probe.py': 1,
    'shot/shot_manifest.py': 1,
    'skirt/skirt_fix_fold.py': 1,
    'skirt/skirt_fix_smooth.py': 1,
    'skirt/skirt_pen_fix.py': 1,
    'skirt/skirt_pen_fix2.py': 2,
    'skirt/skirt_texshot.py': 1,
    'skirt/skirt_topo_pipeline.py': 2,
    'skirt/skirt_vol.py': 1,
    'skirt/skirt_weight_clip.py': 2,
    'skirt/skirt_weight_smooth.py': 1,
    'split/split_head_body.py': 1,
    'texgen/texgen_atlas_pipeline.py': 1,
    'texgen/texgen_plan.py': 1,
    'toollint.py': 1,
    'tools/asset/genintake.py': 2,
    'tools/asset/manifest.py': 2,
    'tools/gate/anim_defect_sweep.py': 1,
    'tools/gate/anim_regression.py': 1,
    'tools/gate/e1_gate.py': 1,
    'tools/gate/flowcheck.py': 2,
    'tools/gate/gate_snapshot.py': 1,
    'tools/gate/layout_audit.py': 2,
    'tools/geometry/long_shell_chain.py': 1,
    'tools/viewer/cdp_harness.py': 1,
    'tools/viewer/home_shot.py': 1,
    'tools/viewer/render_common.py': 3,
    'tools/viewer/sheet_usage.py': 1,
    'tools/viewer/shot_root.py': 1,
    'tools/viewer/turntable_render.py': 1,
    'tools/uv/uv_conncomp_probe.py': 1,
    'tools/viewer/viewer_serve.py': 13,
    'tools/weight/weight_rebind.py': 1,
    'tools/weight/weight_shell_envelope.py': 1,
    'workflows/delivery/delivery.py': 2,
}
