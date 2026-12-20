# -*- coding: utf-8 -*-
"""uv_island_coarsen.py — 相邻 UV 岛合并工具的门面与 CLI 入口（实现已按阶段拆分）。"""
from pathlib import Path
import sys

_ROOT = str(Path(__file__).resolve().parents[2])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


from tools.uv.uv_island_base import (  # noqa: F401,E402
    _natural_crease_mask,
    area,
    chain,
    chart_percentiles,
    combinations,
    cone_penalty,
    cone_step,
    defaultdict,
    detail_regions,
    direction_cones,
    direction_fit,
    edge_fit,
    garment_axes,
    garment_turn,
    groups,
    joined_mesh,
    nearest_rotation,
    np,
    pair_details,
    panels,
    patched_attr,
    path_initial,
    plan,
    positive_step,
    recuts,
    region_links,
    retry,
    safe_relax,
    sigma_penalty,
    skirt_bridges,
    sleeve_fit,
    slit_candidates,
    tail_penalty,
    untangle_seed,
    uv_chart_merge,
    uv_island_count,
    winding_ok,
)
from tools.uv.uv_island_body import (  # noqa: F401,E402
    BodyExchangeContext,
    _body_exchange_summary,
    _exchange_chart_screen_bucket,
    _init_body_exchange_state,
    _queue_body_exchange_options,
    _run_body_exchange_trials,
    body_exchange,
)
from tools.uv.uv_island_local import (  # noqa: F401,E402
    _LOCAL_WELD_DEFAULTS,
    _LOCAL_WELD_LEGACY_KEYS,
    _LocalWeldState,
    local_weld,
    normalize_local_weld_params,
)
from tools.uv.uv_island_prog import (  # noqa: F401,E402
    _PROGRESSIVE_WELD_DEFAULTS,
    _PROGRESSIVE_WELD_LEGACY_KEYS,
    _ProgressiveWeldState,
    cone_linear_status,
    cone_releases,
    crown_moves,
    exchange_valid,
    exchange_weld,
    normalize_progressive_weld_params,
    paid_slits,
    patch_weld,
    progressive_weld,
    root_turn_ok,
    sliding_weld,
)
from tools.uv.uv_island_arap import (  # noqa: F401,E402
    _MULTI_ARAP_DEFAULTS,
    _MULTI_ARAP_LEGACY_KEYS,
    _MULTI_ARAP_MISSING,
    _accept_multi_arap_trial,
    _init_multi_arap_state,
    _multi_arap_cap_fit,
    _multi_arap_chart_moves,
    _multi_arap_safe_retry,
    _multi_arap_try_cone,
    _prepare_multi_arap_candidate,
    _prepare_multi_arap_chart,
    multi_arap,
    normalize_multi_arap_params,
)
from tools.uv.uv_island_slitcap import (  # noqa: F401,E402
    ElasticCapContext,
    TrimSlitsContext,
    NoCandidate,
    area_check,
    cap_borders,
    cap_fit,
    cap_links,
    cap_priority,
    cap_rotation,
    cap_scope_regions,
    elastic_cap_fit,
    manifold_fans,
    protect_strand,
    relax_slit,
    replan_cap,
    shoe_shells,
    shorten_longest,
    slit_trials,
    strand_faces,
    stretch_ok,
    trim_slits,
)
from tools.uv.uv_island_unwrap import (  # noqa: F401,E402
    face_frame,
    leg_paths,
    palm_cuts,
    relax_extremes,
    replan_face,
    torso_paths,
    unwrap_hands,
    unwrap_legs,
    unwrap_silhouette,
    unwrap_torso,
)
from tools.uv.uv_island_merge import (  # noqa: F401,E402
    _MERGE_DEFAULTS,
    _merge_accept_round,
    _merge_finalize_content,
    _merge_optional_stages,
    _merge_pack_result,
    _merge_round_batch,
    _merge_round_pairs,
    _merge_round_trials,
    _prepare_merge_state,
    _replan_merge_scope,
    merge,
    normalize_merge_params,
)
from tools.uv.uv_island_cli import (  # noqa: F401,E402
    _build_parser,
    _load_mesh,
    _no_candidate,
    _run_merge,
    _summarize_output,
    _validate_args,
)


def main():
    parser = _build_parser()
    args = parser.parse_args()
    _validate_args(parser, args)
    mesh = _load_mesh(parser, args)
    try:
        packed, decisions = _run_merge(args, mesh)
    except NoCandidate as error:
        return _no_candidate(args, error)
    report, verdict = _summarize_output(args, mesh, packed, decisions)
    print(len(decisions), sum(row['accepted'] for row in decisions), verdict, report['semantic'], report['reasons'])
    return 0 if verdict in ('OK', 'SEAM_CLEAN') and report['semantic'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
