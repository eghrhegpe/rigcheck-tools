"""Experimental white OBJ planner for upright T-pose hair shells (+X front, Y up, meters)."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uv_regen
import uv_semantic_check as quality
import uv_semantic_core as core
import uv_strand_cut as cut
import uv_verdict
from tools.uv.uv_part_regions import hair_regions
from proc_io import write_json

OBJECTIVES = ('uv_gap_len_mm', 'uv_gap_vis_mm', 'dist_p95', 'error_deg', 'charts')

# OBJ writes six decimals, so a saved atlas may come back half a micron off.
ROUND_TRIP = 5.1e-7


def discover(vertices, faces):
    _, neighbors = cut.metrics.build_edges(faces)
    return hair_regions(vertices, faces, neighbors)


def manifold_core(mesh, ids, floor=.5):
    """Trim faces sitting on a 3+ face edge so the strand planner sees a sheet.

    Tripo fuses hair cards to each other and to the scalp at a few edges. Removing
    those faces keeps the rest of the shell, and the trimmed faces keep their old UV.
    Returns (kept ids, dropped) with the input unchanged when the trim is not safe.
    """
    region = mesh[ids]
    edges, adjacent = cut.metrics.build_edges(region)
    bad = {int(x) for edge, pair in zip(edges, adjacent) if len(pair) > 2 for x in edge}
    if not bad:
        return ids, 0
    keep = np.flatnonzero(~np.isin(region, np.fromiter(bad, int, len(bad))).any(axis=1))
    if len(keep) < max(32, floor * len(ids)):
        return ids, 0
    return ids[keep], len(ids) - len(keep)


def choices(points, role, explore=False):
    height = np.ptp(points[:, 1])
    if explore:
        fraction = float(np.clip(np.median(np.ptp(points, axis=0)) / height * .075, .025, .15))
        crown = np.flatnonzero(points[:, 1] >= points[:, 1].max() - fraction * height)
        center = np.median(points[crown], axis=0)
        order = np.argsort(np.linalg.norm(points - center, axis=1), kind='stable')
        size = max(2, int(np.sqrt(len(crown))))
        for index, strength in enumerate((14, 18, 22, 26, 30, 34)):
            params = dict(root_fraction=fraction, strength=strength,
                          bias=(1.75, 2.25, 2.5)[index % 3], crease=(1., 2.)[index % 2])
            if index % 3:
                params['root_vertices'] = order[:size * (index % 3)].tolist()
            yield params
        return
    crown = np.flatnonzero(points[:, 1] >= points[:, 1].max() - .04 * height)
    center = points[crown].mean(0)
    nearest = np.argsort(np.linalg.norm(points - center, axis=1), kind='stable')
    yield dict(root_fraction=.12, strength=16, bias=2., crease=1.5)
    yield dict(root_fraction=.04, strength=16, bias=2., crease=1.5)
    for count in (3, 9):
        yield dict(root_fraction=.04, root_vertices=nearest[:count].tolist(),
                   strength=20, bias=2., crease=1.5)
    yield dict(root_fraction=.12, strength=16, bias=1., crease=0.)
    if role == 'cap':
        yield dict(root_fraction=.04, root_vertices=nearest[:9].tolist(),
                   strength=28, bias=2., crease=1.5)


def eligible(row):
    return row.get('geometry') in ('SEAM_CLEAN', 'OK') and row.get('semantic') == 'PASS'


def select(rows):
    valid = [row for row in rows if eligible(row)]
    if not valid:
        return [], None
    values = np.array([[row['metrics'][key] for key in OBJECTIVES] for row in valid])
    if not np.isfinite(values).all():
        raise ValueError('nonfinite candidate metrics')
    keep = [index for index, row in enumerate(values)
            if not np.any(np.all(values <= row, axis=1) & np.any(values < row, axis=1))]
    scores = values[keep]
    ratios = (scores - scores.min(0)) / np.maximum(scores.max(0), 1e-12)
    winner = keep[int(np.argmin(ratios.mean(1)))]
    return [valid[index]['name'] for index in keep], valid[winner]['name']


def assess(path, points, faces, growth):
    saved, polygons, lookup, uv = cut.metrics.load_obj(path)
    if not np.array_equal(polygons, faces) or not np.allclose(saved, points, rtol=0, atol=ROUND_TRIP):
        raise RuntimeError('export changed mesh')
    report = cut.score(points, faces, uv[lookup], growth)
    verdict, reasons = uv_verdict.judge(uv_verdict.read_part(str(path), 2048))
    semantic = quality.semantic_audit(*core.load_obj(str(path)), res=2048)
    return dict(geometry=verdict, semantic=semantic['semantic_verdict'],
                reasons=reasons + semantic['reasons'], metrics=report)


def export(path, points, faces, layout):
    uv, corners = np.unique(layout.reshape(-1, 2), axis=0, return_inverse=True)
    uv_regen.write_obj(path, points, uv, zip(faces + 1, corners.reshape(-1, 3) + 1))


def _resolve_options(keys, legacy, opts, defaults):
    """Resolve optional settings; reject unknown or duplicated keyword options."""
    extra = set(opts) - set(keys)
    if extra:
        raise TypeError(f"unknown option: {sorted(extra)[0]}")
    if len(legacy) > len(keys):
        raise TypeError(f"too many positional options (expected at most {len(keys)})")
    positional = set(keys[:len(legacy)])
    duplicate = positional & set(opts)
    if duplicate:
        raise TypeError(f"multiple values for option: {sorted(duplicate)[0]}")
    result = dict(defaults)
    result.update(zip(keys, legacy))
    result.update(opts)
    return result


def _run_candidate(role, index, params, ctx):
    """Generate, pack, export and assess one candidate; errors stay in its row."""
    directory, blender = ctx['directory'], ctx['blender']
    points, faces, growth = ctx['points'], ctx['faces'], ctx['growth']
    name = f'{role}_{index:02d}'
    row = dict(name=name, parameters=params)
    try:
        with tempfile.TemporaryDirectory(prefix='panel_plan_') as temporary:
            work = Path(temporary)
            aligned, _, row['plan'] = cut.generate(points, faces, blender, directory=work,
                                                    refine=True, **params)
            layout = cut.pack(points, faces, aligned, work, blender)
        path = directory / (name + '.obj')
        export(path, points, faces, layout)
        row.update(assess(path, points, faces, growth))
    except (ValueError, RuntimeError, np.linalg.LinAlgError) as error:
        row['error'] = str(error)
    return row


def plan_part(role, ids, vertices, mesh, directory, *legacy, **opts):
    cfg = _resolve_options(('blender', 'explore'), legacy, opts,
                           {'blender': uv_regen.DEFAULT_BLENDER, 'explore': False})
    used, inverse = np.unique(mesh[ids], return_inverse=True)
    points = vertices[used]
    faces = inverse.reshape(-1, 3)
    growth = cut.hair.field(points, faces, np.arange(len(faces)))
    ctx = dict(points=points, faces=faces, growth=growth,
               directory=directory, blender=cfg['blender'])
    rows = []
    for index, params in enumerate(choices(points, role, cfg['explore'])):
        row = _run_candidate(role, index, params, ctx)
        rows.append(row)
        print(row['name'], row.get('geometry'), row.get('semantic'), row.get('error', ''), flush=True)
    frontier, winner = select(rows)
    return dict(faces=len(ids), seed_face=int(ids[0]), candidates=rows, frontier=frontier, winner=winner)


def _load_base_layout(base, vertices, mesh):
    points, faces, lookup, uv = cut.metrics.load_obj(base)
    if (not np.allclose(points, vertices, rtol=0, atol=ROUND_TRIP) or not np.array_equal(faces, mesh)
            or lookup.min() < 0 or lookup.max() >= len(uv) or not np.isfinite(uv).all()):
        raise ValueError('base atlas must match the white mesh and have complete UVs')
    layout = uv[lookup]
    baseline = cut.panels.evaluate(base, vertices, mesh)
    return layout, baseline


def _apply_candidate(layout, role, ids, path, mesh_ctx):
    vertices, mesh = mesh_ctx
    saved, polygons, indices, texture = cut.metrics.load_obj(path)
    if not np.allclose(saved[polygons], vertices[mesh[ids]], rtol=0, atol=ROUND_TRIP):
        raise ValueError('candidate geometry mismatch')
    candidate = texture[indices]
    def area(triangles):
        return np.abs(np.linalg.det(triangles[:, 1:] - triangles[:, :1])).sum()
    ratio = area(layout[ids]) / area(candidate)
    if not np.isfinite(ratio) or ratio <= 0:
        raise ValueError('invalid chart area')
    layout[ids] = candidate * np.sqrt(ratio) + [layout.max() + 1, 0]
    return role


def _evaluate_assembled(path, vertices, mesh, baseline, changed):
    report = cut.panels.evaluate(path, vertices, mesh)
    verdict, reasons = uv_verdict.judge(uv_verdict.read_part(str(path), 2048))
    semantic = quality.semantic_audit(*core.load_obj(str(path)), res=2048)
    regressions = [key for key in ('uv_gap_len_mm', 'uv_gap_vis_mm', 'overlap_pairs',
                                   'degenerate_triangles', 'canonical_flipped_faces', 'flipped_faces')
                   if report[key] > baseline[key]]
    passed = verdict in ('OK', 'SEAM_CLEAN') and semantic['semantic_verdict'] == 'PASS'
    return dict(baseline=baseline, candidate=report, parts=changed, geometry=verdict,
                semantic=semantic['semantic_verdict'], reasons=reasons + semantic['reasons'],
                regressions=regressions, selected='assembled' if passed and not regressions else 'base')


def assemble(vertices, mesh, parts, result, directory, *legacy, **opts):
    cfg = _resolve_options(('base', 'blender'), legacy, opts, {'base': None, 'blender': None})
    if cfg['base'] is None:
        raise TypeError('base is required')
    base, blender = cfg['base'], cfg['blender']
    layout, baseline = _load_base_layout(base, vertices, mesh)
    changed = []
    for role, part in result['parts'].items():
        if not part['winner']:
            continue
        path = directory / (part['winner'] + '.obj')
        changed.append(_apply_candidate(layout, role, parts[role], path, (vertices, mesh)))
    if not changed:
        return dict(baseline=baseline, selected='base', reason='no eligible parts')
    with tempfile.TemporaryDirectory(prefix='plan_pack_') as temporary:
        packed = cut.pack(vertices, mesh, layout, Path(temporary), blender)
    path = directory / 'assembled.obj'
    export(path, vertices, mesh, packed)
    return _evaluate_assembled(path, vertices, mesh, baseline, changed)

def _prepare_white(parser, args):
    if args.report.suffix.lower() != '.json' or args.report.resolve() == args.output.resolve():
        parser.error('use a separate JSON report file')
    if args.output.exists() or args.report.exists():
        parser.error('use new output directory and report')
    vertices, texture, raw = uv_regen.read_obj(args.white)
    faces = np.array([row[0] for row in raw], dtype=int) - 1
    if len(texture) or not faces.size or faces.min() < 0 or faces.max() >= len(vertices):
        parser.error('expected zero-UV OBJ with positive vertex indices')
    parts = discover(vertices, faces)
    trimmed = {}
    for role in list(parts):
        parts[role], dropped = manifold_core(faces, parts[role])
        if dropped:
            trimmed[role] = dict(dropped=dropped, faces=len(parts[role]))
    return vertices, faces, parts, trimmed


def _run_parts(args, parts, vertices, faces, result):
    for role in dict.fromkeys(args.parts):
        if role in parts:
            result['parts'][role] = plan_part(role, parts[role], vertices, faces, args.output,
                                              args.blender, args.explore)
        else:
            result['parts'][role] = dict(winner=None, reason='not detected')
        write_json(args.report, result, indent=2)
    return {role: part['winner'] for role, part in result['parts'].items()}


def _run_whole(args, vertices, faces, parts, result):
    layout, _, _ = cut.panels.unwrap(vertices, faces, args.blender, 16, 2., sleeves=True)
    base = args.output / 'base.obj'
    export(base, vertices, faces, layout)
    result['whole'] = assemble(vertices, faces, parts, result, args.output, base, args.blender)
    write_json(args.report, result, indent=2)
    if result['whole']['selected'] != 'assembled':
        print('kept baseline; assembled candidate not accepted')
        return False
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('white', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--whole', action='store_true', help='generate a full baseline, insert winners and audit the repack')
    parser.add_argument('--blender', default=uv_regen.DEFAULT_BLENDER)
    parser.add_argument('--explore', action='store_true', help='use bounding-box-derived root sizes and alternate solver settings')
    parser.add_argument('--parts', nargs='+', choices=('tail', 'cap', 'fringe'), default=['tail', 'cap', 'fringe'])
    args = parser.parse_args()
    vertices, faces, parts, trimmed = _prepare_white(parser, args)
    args.output.mkdir(parents=True, exist_ok=False)
    result = dict(source=args.white.name, faces=len(faces), objectives=OBJECTIVES, explore=args.explore,
                  parts={}, trim=trimmed)
    winners = _run_parts(args, parts, vertices, faces, result)
    if args.whole and not _run_whole(args, vertices, faces, parts, result):
        return 1
    print(json.dumps(winners))
    return 0 if all(winners.values()) else 1

if __name__ == '__main__':
    raise SystemExit(main())
