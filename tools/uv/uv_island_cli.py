# -*- coding: utf-8 -*-
"""uv_island_cli.py — island_coarsen 命令行解析、校验、加载与报告输出 helper。"""
import argparse
import tempfile
from pathlib import Path
from tools.uv.uv_island_base import np, panels, plan, retry
from tools.uv.uv_island_slitcap import strand_faces
from tools.uv.uv_island_merge import merge


def _build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--blender', default=plan.uv_regen.DEFAULT_BLENDER)
    parser.add_argument('--rounds', type=int, default=16)
    parser.add_argument('--forward-cluster', action='store_true', help='require a common forward rotation during final crown grouping')
    parser.add_argument('--protect-crown',action='store_true',help='try alternative longitudinal cuts with per-sample growth protection')
    parser.add_argument('--face-seed', type=int, help='zero-based face on isolated head shell (+X front, Y up)')
    parser.add_argument('--strand-seed', type=int, help='replan the isolated hair shell containing this zero-based face with --scope crown')
    parser.add_argument('--scope', choices=('body', 'hair', 'sleeve', 'details', 'footwear', 'hands', 'legs', 'torso', 'cap', 'crown', 'face', 'skirt'), default='body')
    parser.add_argument('--edge-only', action='store_true', help='fit detail islands along a single edge')
    parser.add_argument('--recut', action='store_true', help='rebuild local corner connectivity around shared edges')
    parser.add_argument('--group-size', type=int, choices=range(2, 6), default=2)
    parser.add_argument('--small-first', action='store_true', help='prioritize groups with fewer faces')
    parser.add_argument('--limit', type=float, choices=(2., 2.5, 3.), default=2.)
    parser.add_argument('--pair-nonmanifold', action='store_true',
                        help='post-process detail UVs on 3-6 face edges; use --rounds 0 for pairing alone')
    parser.add_argument('--long-first', action='store_true', help='recut long shared boundaries first')
    parser.add_argument('--slit-rounds', type=int, default=0, help='shorten internal UV cuts outside hair and sleeves')
    parser.add_argument('--boundary-weld', action='store_true', help='also close full interfaces, retaining cycles')
    parser.add_argument('--stretch-delta', type=float, help='maximum local p95 and p99 increase per operation')
    parser.add_argument('--tail-slits', action='store_true', help='target only ponytail in slit pass')
    parser.add_argument('--local-slit', action='store_true',
                        help='relax the longest skirt slit from existing UVs; use --scope skirt --rounds 0')
    parser.add_argument('--arap', action='store_true', help='use rotation-aware local slit relaxation')
    parser.add_argument('--crown-relocate', type=int, default=0,
                        help='joint and crease-release budget per mode per crown chart with --arap-multi')
    parser.add_argument('--arap-multi', type=int, default=0, help='max best slit welds per chart, body scope, rounds 0')
    parser.add_argument('--elastic-cap', action='store_true', help='guard and relax joined crown charts')
    parser.add_argument('--crease-path', type=int, default=0, help='release 2 to N connected crease edges')
    parser.add_argument('--path-init', choices=('rigid','tutte','slim','safe','safe-area','safe-tail','safe-cone','progressive','sliding','patch','exchange'),
                        help='safe modes retry invalid crease moves with positive ARAP steps, optionally targeting 3D area or p95/p99 (safe-tail), sliding adds area floors and tangential motion to progressive closure, patch protects a coplanar pair and its one-ring, exchange trades two old seam edges for one fold path')
    parser.add_argument('--garment-flow',action='store_true',help='use 5 degree semantic garment cones with --body-exchange')
    parser.add_argument('--body-exchange',type=int,help='global fold exchange trial budget with --arap-multi 1, sigma >= 0.5')
    parser.add_argument('--body-exchange-summary', action='store_true',
                        help='report shortlisted, attempted and untried options per region for --body-exchange')
    parser.add_argument('--joint-release',action='store_true',help='with --garment-flow, close slit groups while releasing 3 to 8 hidden fold edges and forbid chart growth')
    parser.add_argument('--path-candidate',type=int,help='one-based candidate in the deterministic first pass')
    return parser


def _validate_args(parser, args):
    if args.body_exchange_summary and args.body_exchange is None:
        parser.error('--body-exchange-summary requires --body-exchange')
    if args.garment_flow and not args.body_exchange:
        parser.error('--garment-flow requires --body-exchange')
    if args.joint_release and (not args.garment_flow or args.rounds or args.arap_multi != 1):
        parser.error('--joint-release requires --garment-flow, --arap-multi 1 and --rounds 0')
    if args.body_exchange is not None:
        if args.body_exchange<1 or args.arap_multi!=1 or args.crown_relocate or args.path_init or args.crease_path:
            parser.error('--body-exchange requires --arap-multi 1 without crown options')
    if args.path_candidate is not None and (args.path_candidate<1 or args.path_init not in ('progressive','sliding','patch','exchange')
                                             or args.arap_multi!=1 or args.rounds!=0):
        parser.error('--path-candidate requires progressive/sliding/patch/exchange, --arap-multi 1 and --rounds 0')
    if args.path_init and not args.crease_path:
        parser.error('--path-init requires --crease-path')
    if args.crease_path and (not args.crown_relocate or not 2 <= args.crease_path <= 8):
        parser.error('--crease-path requires --crown-relocate and depth 2..8')
    if args.elastic_cap and (args.scope != 'cap' or args.slit_rounds):
        parser.error('--elastic-cap requires --scope cap without slit rounds')
    if (args.scope == 'face') != (args.face_seed is not None):
        parser.error('--scope face requires --face-seed and vice versa')
    if args.forward_cluster and not args.protect_crown:
        parser.error('--forward-cluster requires --protect-crown')
    if args.protect_crown and (args.scope != 'crown' or args.strand_seed is not None):
        parser.error('--protect-crown requires whole crown')
    if args.strand_seed is not None and args.scope != 'crown':
        parser.error('--strand-seed requires --scope crown')
    if args.crown_relocate < 0 or (args.crown_relocate and not args.arap_multi):
        parser.error('--crown-relocate requires --arap-multi and a positive budget')
    if args.arap_multi:
        if (args.arap_multi < 0 or args.scope != 'body' or args.rounds or args.slit_rounds
                or args.recut or args.pair_nonmanifold or args.long_first or args.boundary_weld):
            parser.error('--arap-multi requires standalone --scope body --rounds 0 and positive count')
        if args.stretch_delta is None:
            args.stretch_delta = .05
    if args.arap and not args.local_slit:
        parser.error('--arap requires --local-slit')
    if args.local_slit and (args.scope != 'skirt' or args.rounds or args.slit_rounds):
        parser.error('--local-slit requires --scope skirt --rounds 0 and no slit rounds')
    if args.scope in ('footwear', 'hands', 'legs', 'torso', 'crown', 'face') and (args.pair_nonmanifold or args.slit_rounds or args.recut
                                 or args.long_first or args.boundary_weld or args.stretch_delta is not None):
        parser.error('footwear/hands/legs/torso/crown/face is a standalone re-unwrap')
    if args.scope == 'skirt':
        if args.tail_slits or args.pair_nonmanifold:
            parser.error('skirt only processes skirt panels')
        args.long_first = True
    if args.scope == 'cap':
        if args.tail_slits or args.pair_nonmanifold:
            parser.error('cap only processes crown hair')
        args.long_first = True
    if args.boundary_weld:
        args.long_first = True
    if args.stretch_delta is not None and (not np.isfinite(args.stretch_delta) or args.stretch_delta < 0):
        parser.error('expected finite nonnegative stretch delta')
    if args.tail_slits and not args.slit_rounds:
        parser.error('--tail-slits requires --slit-rounds')
    if args.slit_rounds < 0:
        parser.error('negative slit rounds')
    if args.long_first:
        if args.group_size != 2 or args.edge_only:
            parser.error('--long-first requires pairwise re-unwrapping')
        args.recut = True
    if args.edge_only:
        if args.scope != 'details' or args.group_size != 2:
            parser.error('--edge-only requires detail pairs')
        args.recut = True
    if args.small_first and args.group_size == 2:
        parser.error('--small-first requires groups of 3 to 5')
    if args.group_size > 2 and not args.recut:
        parser.error('larger groups require --recut')
    if args.output.exists() or args.report.exists() or args.report.suffix.lower() != '.json' or args.output.suffix.lower() != '.obj':
        parser.error('use fresh OBJ and JSON paths')


def _load_mesh(parser, args):
    v, uv, f, ft = plan.core.load_obj(str(args.source))
    if not len(f) or any(len(row) != 3 for row in f):
        parser.error('expected triangles')
    f, ft = f.astype(int), ft.astype(int)
    if ft.min() < 0 or ft.max() >= len(uv) or f.min() < 0 or f.max() >= len(v):
        parser.error('incomplete mesh or UV')
    return v, uv, f, ft


def _run_merge(args, mesh):
    v, uv, f, ft = mesh
    with tempfile.TemporaryDirectory(prefix='island_retry_') as tmp:
        return merge(
            v, f, ft, uv, Path(tmp), args.blender, args.rounds, args.limit,
            recut=args.recut, group_size=args.group_size, small_first=args.small_first,
            scope=args.scope, edge_only=args.edge_only,
            pair_nonmanifold=args.pair_nonmanifold, long_first=args.long_first,
            slit_rounds=args.slit_rounds, boundary_weld=args.boundary_weld,
            delta=args.stretch_delta, tail_only=args.tail_slits,
            local_slit=args.local_slit, arap=args.arap, multi=args.arap_multi,
            strand_seed=args.strand_seed, protect_crown=args.protect_crown,
            face_seed=args.face_seed, forward_cluster=args.forward_cluster,
            relocate=args.body_exchange or args.crown_relocate, elastic=args.elastic_cap,
            depth=args.crease_path,
            init=('garment-flow' if args.garment_flow else 'body-exchange' if args.body_exchange else args.path_init),
            candidate_id=args.path_candidate, joint_release=args.joint_release,
            body_exchange_summary=args.body_exchange_summary)


def _no_candidate(args, error):
        # A rejected re-unwrap is evidence, not a crash: keep the candidate ledger on disk.
        args.output.parent.mkdir(exist_ok=True, parents=True)
        plan.write_json(args.report, dict(source=str(args.source), scope=args.scope, failed=True,
                                          error=str(error), candidates=error.rows, limit=args.limit,
                                          strand_seed=args.strand_seed), indent=2)
        print(0, 0, 'NO_CANDIDATE', args.scope, [str(error)])
        return 1


def _summarize_output(args, mesh, packed, decisions):
    v, uv, f, ft = mesh
    texture, indices = np.unique(packed.reshape(-1, 2), axis=0, return_inverse=True)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    retry.legal.write_uv_obj_preserving(args.source, args.output, v, texture, f, indices.reshape(-1, 3), v, f)
    before = panels.evaluate(args.source, v, f)
    after = panels.evaluate(args.output, v, f)
    semantic = plan.quality.semantic_audit(*plan.core.load_obj(str(args.output)), res=2048)
    verdict, reasons = plan.uv_verdict.judge(plan.uv_verdict.read_part(str(args.output), 2048))
    report = dict(source=str(args.source), before=before, after=after, history=decisions, scope=args.scope,
                  edge_only=args.edge_only, pair_nonmanifold=args.pair_nonmanifold, long_first=args.long_first,
                  limit=args.limit, recut=args.recut, group_size=args.group_size, small_first=args.small_first,
                  boundary_weld=args.boundary_weld, stretch_delta=args.stretch_delta, tail_slits=args.tail_slits,
                  slit_rounds=args.slit_rounds, local_slit=args.local_slit, arap=args.arap,
                  geometry=verdict, semantic=semantic['semantic_verdict'],
                  reasons=reasons + semantic['reasons'])
    if args.face_seed is not None:
        report['face_seed'] = args.face_seed
    if args.arap_multi:
        if args.crown_relocate:
            report['crown_relocate'] = args.crown_relocate
            if args.crease_path:
                report['crease_path'] = args.crease_path
                if args.path_init:
                    report['path_init'] = args.path_init
                    if args.path_candidate is not None:
                        report['path_candidate'] = args.path_candidate
        if args.body_exchange:
            report['body_exchange'] = args.body_exchange
            report['garment_flow'] = args.garment_flow
            report['joint_release'] = args.joint_release
        report['arap_multi'] = args.arap_multi
        report['arap'] = True
    if args.elastic_cap:
        report['elastic_cap'] = True
    if args.arap_multi or args.scope in ('hair', 'cap', 'crown'):
        _, saved, _, lookup = plan.core.load_obj(str(args.output))
        report['directions'] = {}
        audit_regions = plan.discover(v, f)
        if args.strand_seed is not None:
            report['strand_seed'] = args.strand_seed
            audit_regions['strand'] = strand_faces(f, args.strand_seed)
        for name, ids in audit_regions.items():
            hair = plan.cut.hair
            field = hair.field(v, f, ids)
            report['directions'][name] = [hair.stats(*hair.angles(v, f, ids, t, field)[1:])
                                          for t in (uv[ft], saved[lookup.astype(int)])]
    plan.write_json(args.report, report, indent=2)
    return report, verdict
