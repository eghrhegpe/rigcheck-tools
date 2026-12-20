# -*- coding: utf-8 -*-
"""uv_incremental_weld.py — 增量式切口缝合求解器的门面与 CLI 入口（实现已按阶段拆分）。"""
from pathlib import Path
import sys

_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


from tools.uv.uv_weld_topology import (  # noqa: F401,E402
    _REQUIRED,
    _pairs_vt,
    _raise_missing_required,
    _seam_component_groups,
    _union_find,
    _vt_adjacency,
    _vt_components,
    facade_attr,
    region_geodesic_rings,
    resolve_corner_pairs,
    simulate_weld_topology,
)
from tools.uv.uv_weld_metrics import (  # noqa: F401,E402
    _distortion,
    _distortion_limits,
    _distortion_within_limit,
    _faces_for_vts,
    _legal_on_faces,
    _rounded_distortion,
    _tri_signed_area2,
    _triangles,
    seam_cut_length_mm,
    seam_uv_gap,
)
from tools.uv.uv_weld_rigid import (  # noqa: F401,E402
    _ALIGN_COMPONENT_GROUP_DEFAULTS,
    _ALIGN_COMPONENT_GROUP_LEGACY_KEYS,
    _ComponentMeshContext,
    _FIT_COMPONENT_PAIR_DEFAULTS,
    _FIT_COMPONENT_PAIR_LEGACY_KEYS,
    _RIGID_PREALIGN_DEFAULTS,
    _RIGID_PREALIGN_LEGACY_KEYS,
    _SEARCH_LEGAL_ALPHA_DEFAULTS,
    _SEARCH_LEGAL_ALPHA_LEGACY_KEYS,
    _align_component_group,
    _fit_component_pair,
    _repair_merged_seam_targets,
    _search_legal_alpha,
    _snap_merge_seam,
    _snap_merge_seam_mode,
    normalize_align_component_group_params,
    normalize_fit_component_pair_params,
    normalize_rigid_prealign_params,
    normalize_search_legal_alpha_params,
    rigid_prealign_uv,
)
from tools.uv.uv_weld_local import (  # noqa: F401,E402
    _LocalUvState,
    _SOLVE_LOCAL_UV_DEFAULTS,
    _SOLVE_LOCAL_UV_LEGACY_KEYS,
    normalize_solve_local_uv_params,
    solve_local_uv,
)
from tools.uv.uv_weld_closure import (  # noqa: F401,E402
    SeamWeldOptions,
    _CLOSURE_MODES,
    _ClosedSeamTopology,
    _ClosureContext,
    _RELAX_ALPHAS,
    _WeldOptions,
    _audit_closure_candidate,
    _closed_seam_topology,
    _make_closure_result,
    _rigid_align_uv_to_reference,
    _solve_closed_uv,
    _try_exact_closure_modes,
    _try_relax_closed_candidate,
    _try_repair_exact_merge,
    normalize_seam_weld_options,
)
from tools.uv.uv_weld_orch import (  # noqa: F401,E402
    _FinalClosureInputs,
    _NoAcceptState,
    _check_increment_candidate,
    _handle_final_rejection,
    _handle_no_accepted,
    _incremental_seam_weld_impl,
    _prepare_weld_state,
    _record_closure_choice,
    _run_zero_cut_control,
    _select_final_closure,
    _try_increment_step,
    _try_prealign_exact_closure,
    incremental_seam_weld,
)
from tools.uv.uv_weld_cli import (  # noqa: F401,E402
    _load_uv_obj,
    main,
)


if __name__ == "__main__":
    raise SystemExit(main())
