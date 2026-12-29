# -*- coding: utf-8 -*-
"""tools/geometry/obj_facing.py — 兼容转发：唯一实现已下沉 core/obj_facing.py（2026-12-20，解 domain→tools 依赖）。

新代码请直接 `from core import obj_facing`；旧路径继续可用（shim 保留 script 入口）。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.obj_facing import (  # noqa: E402,F401
    HERE, AXIS_NAME, IOU_OK, IOU_MID, CONTRAST_OK, CONTRAST_MID, HEAD_BAND, CHEST_BAND,
    WAIST_BAND, HIP_BAND, C1_STRENGTH_MIN, S1_BANDS, S1_OK, S1_MID, _cloud_from_topo,
    load_cloud, load_glb_cloud, _comp_ids, stray_mask, up_frame, _thin, _iou_mirror,
    mirror_fit, _snap, sign_cues, decide, _body_mask, _body, analyze, facing_from_arrays,
    facing_from_scene, view_rot_for_facing, render_candidates, _analyze_blender, render,
    _via_blender, main, plain_facing_line, render_candidate_notes, plain_explanation_lines,
)

if __name__ == "__main__":
    from core.obj_facing import main as _rc_main
    _rc_sys.exit(_rc_main(_rc_sys.argv[1:]))
