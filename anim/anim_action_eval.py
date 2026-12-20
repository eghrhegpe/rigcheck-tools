# -*- coding: utf-8 -*-
"""anim/anim_action_eval.py — 兼容转发：唯一实现已下沉 core/anim_action_eval.py（2026-12-20，解 pose→anim 依赖）。

旧调用点（含族内裸 import `anim_action_eval`、`from anim.anim_action_eval import ...`）继续可用；
新代码请直接 `from core import anim_action_eval`。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))
if _rc_ROOT in _rc_sys.path:
    _rc_sys.path.remove(_rc_ROOT)
_rc_sys.path.insert(0, _rc_ROOT)
from core.anim_action_eval import (  # noqa: E402,F401
    action_window, slot_matches_arm, _strip_timing, nla_references, _choose_nla_ref,
    build_action_plan, prepare_action, SAMPLING_ACTION_LOCAL, SAMPLING_NLA_SCENE,
    SAMPLING_NLA_ANIMATED, plan_sampling_domain, strip_cycle_count, scene_frame_for_action,
    plan_sampling_window, iter_plan_frames, set_frame, ActionEvaluationContext,
    action_evaluation_context, iter_action_frames, _edge_length_arrays, edge_length_ratio,
    measure_edge_metrics, measure_edge_deform,
)
