"""Orient independent long-hair UV islands toward -V, preserving geometry and relative scale."""
import argparse
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uv_semantic_panels as panels
import uv_semantic_direction as direction
import uv_semantic_core as core
import uv_peek
import uv_regen
from proc_io import write_json
from core import uv_params as _uv_params
import uv_seam_metrics as metrics
from core.topo import components


def strand(vertices, mesh, seed=None):
    adjacent = metrics.build_edges(mesh)[1]
    labels, sizes = components(len(mesh), [pair for pair in adjacent if len(pair) == 2])
    labels = np.asarray(labels)
    if seed is not None:
        if not 0 <= seed < len(mesh):
            raise ValueError('seed must be a zero-based triangle index')
        return np.flatnonzero(labels == labels[seed])
    height = np.ptp(vertices[:, 1])
    if height <= 0:
        raise ValueError('expected upright Y axis')
    candidates = []
    for index, count in enumerate(sizes):
        if count < 32:
            continue
        subset = np.flatnonzero(labels == index)
        points = vertices[mesh[subset]].reshape(-1, 3)
        top = (points[:, 1].max() - vertices[:, 1].min()) / height
        if top > .9 and .32 < np.ptp(points[:, 1]) / height < .8:
            candidates.append(subset)
    if len(candidates) != 1:
        raise ValueError('ambiguous long strand; supply --seed-face')
    return candidates[0]


def field(vertices, mesh, subset, fraction=.12):
    span = np.ptp(vertices[mesh[subset], 1])
    if span <= 0 or not 0 < fraction < 1:
        raise ValueError('expected vertical strand and 0 < root fraction < 1')
    return direction.build_growth_field(vertices, mesh, subset, top_frac=span * fraction)[1]


def angles(vertices, mesh, subset, triangles, growth):
    samples = []
    for index in subset:
        vector, area, length = core.face_uv_dir(*vertices[mesh[index]], *triangles[index], growth[index])
        if length > 1e-12 and area > 0:
            samples.append((index, np.arctan2(vector[0], -vector[1]), area))
    if not samples:
        raise ValueError('no measurable hair directions')
    indices, radians, weights = np.array(samples).T
    return indices.astype(int), radians, weights


def stats(radians, weights):
    errors = np.abs(np.angle(np.exp(1j * radians)))
    return dict(samples=len(errors), error_deg=float(np.degrees(np.average(errors, weights=weights))),
                rev90=float(np.average(errors > np.pi / 2, weights=weights)),
                rev120=float(np.average(errors > 2 * np.pi / 3, weights=weights)))


_ORIENT_DEFAULTS = {"rotate": True}
_ORIENT_LEGACY_KEYS = ("rotate",)
normalize_orient_params = _uv_params.make_param_normalizer(_ORIENT_DEFAULTS, "orient")


def orient(vertices, mesh, subset, triangles, growth, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _ORIENT_LEGACY_KEYS]
    if bad:
        raise TypeError("orient() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_ORIENT_LEGACY_KEYS):
        raise TypeError("orient() takes from 5 to 6 positional arguments but %d were given"
                        % (len(legacy) + 5))
    cfg = _uv_params.bind_legacy_options(
        normalize_orient_params, _ORIENT_LEGACY_KEYS, legacy, options, "orient")
    rotate = cfg["rotate"]
    uv, lookup = np.unique(triangles.reshape(-1, 2), axis=0, return_inverse=True)
    roots, count = uv_peek.uv_topo_face_labels((mesh + 1).tolist(),
        (lookup.reshape(-1, 3) + 1).tolist(), uv.tolist(), len(vertices))
    roots = np.array(roots)
    indices, radians, weights = angles(vertices, mesh, subset, triangles, growth)
    report = stats(radians, weights)
    report.update(islands=count, strand_islands=len(set(roots[subset])), rotated=0)
    result = triangles.copy()
    allowed = np.zeros(len(mesh), bool)
    allowed[subset] = True
    for root in np.unique(roots[indices]) if rotate else []:
        group = np.flatnonzero(roots == root)
        if not allowed[group].all():
            continue
        mask = roots[indices] == root
        local, area = radians[mask], weights[mask]
        rotation = -np.angle(np.sum(area * np.exp(1j * local)))
        before = stats(local, area)
        after = stats(local + rotation, area)
        if after['error_deg'] >= before['error_deg'] or after['rev90'] > before['rev90']:
            continue
        cosine, sine = np.cos(rotation), np.sin(rotation)
        center = triangles[group].mean((0, 1))
        result[group] = (triangles[group] - center) @ np.array([[cosine, sine], [-sine, cosine]]) + center
        report['rotated'] += 1
    return result, report


_REQUIRED = object()
_MERGE_ROUND_DEFAULTS = {
    "growth": _REQUIRED, "blender": _REQUIRED, "directory": _REQUIRED, "step": _REQUIRED,
}
_MERGE_ROUND_LEGACY_KEYS = ("growth", "blender", "directory", "step")
normalize_merge_round_params = _uv_params.make_param_normalizer(
    _MERGE_ROUND_DEFAULTS, "merge_round")


def _missing_merge_round_options(cfg):
    missing = [key for key in _MERGE_ROUND_LEGACY_KEYS if cfg[key] is _REQUIRED]
    if not missing:
        return
    suffix = "" if len(missing) == 1 else "s"
    if len(missing) == 1:
        quoted = "'%s'" % missing[0]
    else:
        quoted = ", ".join("'%s'" % key for key in missing[:-1]) + ", and '%s'" % missing[-1]
    raise TypeError("merge_round() missing %d required positional argument%s: %s"
                    % (len(missing), suffix, quoted))


def _chain_run(valid):
    run = [valid.pop(0)]
    covered = set(run[0])
    while valid:
        next_edge = next((edge for edge in valid if len(covered.intersection(edge)) == 1), None)
        if next_edge is None:
            break
        run.append(next_edge)
        covered.update(next_edge)
        valid.remove(next_edge)
    return run


def _build_edge_batches(vertices, mesh, subset, triangles, growth):
    from collections import defaultdict
    from core.topo import lazy_union_find
    local = mesh[subset]
    edges, adjacent = metrics.build_edges(local)
    uv, corners = np.unique(triangles[subset].reshape(-1, 2), axis=0, return_inverse=True)
    labels = metrics.chart_id(local, corners.reshape(-1, 3), uv, edges, adjacent)
    shared = defaultdict(list)
    tangents = {}
    for edge, pair in zip(edges, adjacent):
        if len(pair) != 2 or labels[pair[0]] == labels[pair[1]]:
            continue
        shared[tuple(sorted(labels[pair]))].append(edge)
        tangents[tuple(edge)] = growth[subset[pair[0]]]
    if not shared:
        return None
    batches = []
    point_blocks = []
    face_blocks = []
    offset = 0
    for pair, boundary in shared.items():
        ids = subset[np.isin(labels, pair)]
        keys = np.column_stack((mesh[ids].ravel(), triangles[ids].reshape(-1, 2)))
        unique, inverse = np.unique(keys, axis=0, return_inverse=True)
        local_mesh = inverse.reshape(-1, 3)
        nodes = defaultdict(set)
        for key, vertex in enumerate(unique[:, 0]):
            nodes[int(vertex)].add(key)
        valid = [(left, right) for left, right in boundary if len(nodes[left]) == len(nodes[right]) == 2]
        valid.sort(key=lambda edge: -np.linalg.norm(vertices[edge[0]] - vertices[edge[1]]))
        if not valid:
            continue
        run = _chain_run(valid)
        for size in sorted({len(run), max(1, len(run)//2), 1}, reverse=True):
            find, union, _ = lazy_union_find()
            for vertex in set(np.ravel(run[:size])):
                union(*nodes[vertex])
            _, first, remap = np.unique([find(index) for index in range(len(unique))], return_index=True, return_inverse=True)
            points = vertices[unique[first, 0].astype(int)]
            polys = remap[local_mesh]
            point_blocks.append(points)
            face_blocks.append(polys + offset)
            offset += len(points)
            length = sum(np.linalg.norm(vertices[left] - vertices[right]) for left, right in run[:size])
            cross = sum(abs((vertices[left] - vertices[right]) @ tangents[(left, right)]) for left, right in run[:size])
            batches.append((pair, ids, polys, length, cross))
    if not batches:
        return None
    return batches, point_blocks, face_blocks


def _merge_candidates(vertices, mesh, growth, state):
    triangles, batches, trial = state["triangles"], state["batches"], state["trial"]
    area = metrics.face_areas3(vertices, mesh)
    start = 0
    options = []
    for pair, ids, polys, length, cross in batches:
        candidate = trial[start:start + len(ids)]
        start += len(ids)
        if not panels.continuous(polys, candidate) or not panels.acceptable(area[ids], candidate, 1.6):
            continue
        local_growth = {index: growth[face] for index, face in enumerate(ids)}
        _, radians, weights = angles(vertices, mesh[ids], np.arange(len(ids)), candidate, local_growth)
        angle = -np.angle(np.sum(weights * np.exp(1j * radians)))
        after = stats(radians + angle, weights)
        _, old, old_weights = angles(vertices, mesh, ids, triangles, growth)
        before = stats(old, old_weights)
        if after['error_deg'] > before['error_deg'] + 1 or after['rev90'] > before['rev90'] + .003:
            continue
        cosine, sine = np.cos(angle), np.sin(angle)
        oriented = candidate @ np.array([[cosine, sine], [-sine, cosine]])
        original_area = np.abs(np.linalg.det(triangles[ids, 1:] - triangles[ids, :1])).sum()
        new_area = np.linalg.det(oriented[:, 1:] - oriented[:, :1]).sum()
        if original_area <= 0:
            continue
        oriented *= np.sqrt(original_area / new_area)
        options.append((2 * length - cross, pair, ids, oriented, length))
    return options


def _place_merges(triangles, options):
    output = triangles.copy()
    taken = set()
    accepted = []
    for _, pair, ids, oriented, length in sorted(options, key=lambda option: -option[0]):
        if not taken.isdisjoint(pair):
            continue
        taken.update(pair)
        output[ids] = oriented - oriented.min((0, 1)) + [output.max() + .05, 0]
        accepted.append(dict(faces=len(ids), chain_length=float(length)))
    return output, accepted


def merge_round(vertices, mesh, subset, triangles, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _MERGE_ROUND_LEGACY_KEYS]
    if bad:
        raise TypeError("merge_round() got an unexpected keyword argument '%s'" % bad[0])
    cfg = _uv_params.bind_legacy_options(
        normalize_merge_round_params, _MERGE_ROUND_LEGACY_KEYS,
        legacy, options, "merge_round")
    _missing_merge_round_options(cfg)
    growth, blender, directory, step = (
        cfg["growth"], cfg["blender"], cfg["directory"], cfg["step"])
    built = _build_edge_batches(vertices, mesh, subset, triangles, growth)
    if built is None:
        return triangles, []
    batches, point_blocks, face_blocks = built
    source = Path(directory) / f'join{step}.npz'
    dest = source.with_suffix('.npy')
    np.savez(source, verts=np.vstack(point_blocks), faces=np.vstack(face_blocks))
    uv_regen.blender_script(panels.SCRIPT, [str(source), str(dest), 'join'], blender)
    trial = np.load(dest).astype(float)
    options = _merge_candidates(vertices, mesh, growth,
                                {"triangles": triangles, "batches": batches, "trial": trial})
    return _place_merges(triangles, options)

def place_changes(mesh, subset, original, merged):
    import uv_legalize as legal
    uv, corners = np.unique(merged[subset].reshape(-1, 2), axis=0, return_inverse=True)
    local = mesh[subset]
    labels = metrics.chart_id(local, corners.reshape(-1, 3), uv, *metrics.build_edges(local))
    changed = np.any(original[subset] != merged[subset], axis=(1, 2))
    output = original.copy()
    lookup = np.arange(mesh.size).reshape(mesh.shape)
    placed = []
    groups = [subset[labels == key] for key in np.unique(labels[changed])]
    for ids in sorted(groups, key=len, reverse=True):
        occupied = legal._raster_occupancy(output.reshape(-1, 2), mesh, lookup, ids, 1024)
        if occupied is None:
            raise RuntimeError('fixed placement requires Pillow')
        trial = merged[ids]
        shifts = legal._find_free_shifts(trial.reshape(-1, 2), mesh[ids], lookup[:len(ids)],
                                         range(len(ids)), occupied, 1024, pad_px=2)
        for shift in shifts:
            moved = np.round(trial + shift, 6)
            if moved.min() < 0 or moved.max() > 1:
                continue
            nearby = np.all((output.max(1) >= moved.min((0, 1))) &
                            (output.min(1) <= moved.max((0, 1))), axis=1)
            nearby[ids] = False
            if not legal._pair_overlap(moved, output[nearby])[0]:
                output[ids] = moved
                placed.append(len(ids))
                break
    return output, placed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--seed-face', type=int)
    parser.add_argument('--root-fraction', type=float, default=.12)
    parser.add_argument('--merge-rounds', type=int, default=0, help='experimental partial-chain merges before packing')
    parser.add_argument('--control', action='store_true', help='repack without orientation')
    parser.add_argument('--fixed', action='store_true', help='merge an already oriented atlas without moving unrelated islands')
    parser.add_argument('--blender', default=uv_regen.DEFAULT_BLENDER)
    args = parser.parse_args()
    if args.fixed and not args.merge_rounds:
        parser.error('--fixed requires --merge-rounds')
    if args.merge_rounds < 0 or (args.control and args.merge_rounds):
        parser.error('use nonnegative merge rounds outside control mode')
    if args.output.exists() or args.report.exists() or args.output.resolve() == args.report.resolve():
        parser.error('provide two fresh output paths')
    points, faces, lookup, texture = metrics.load_obj(args.source)
    if not len(faces) or lookup.min() < 0 or lookup.max() >= len(texture):
        parser.error('requires existing UVs for every face corner; run uv_semantic_panels first')
    if faces.min() < 0 or faces.max() >= len(points) or not np.isfinite(texture).all():
        parser.error('invalid mesh or texture coordinates')
    vertices, inverse = np.unique(points, axis=0, return_inverse=True)
    mesh = inverse[faces]
    subset = strand(vertices, mesh, args.seed_face)
    growth = field(vertices, mesh, subset, args.root_fraction)
    rotated, before = orient(vertices, mesh, subset, texture[lookup], growth, not (args.control or args.fixed))
    with tempfile.TemporaryDirectory(prefix='hair_uv_') as directory:
        merges = []
        for step in range(args.merge_rounds):
            rotated, accepted = merge_round(vertices, mesh, subset, rotated, growth, args.blender, directory, step)
            if not accepted:
                break
            merges.append(accepted)
        if args.fixed:
            output, placed = place_changes(mesh, subset, texture[lookup], rotated)
        else:
            source = Path(directory) / 'mesh.npz'
            packed = source.with_suffix('.npy')
            np.savez(source, verts=vertices, faces=mesh, uv=rotated)
            uv_regen.blender_script(panels.SCRIPT, [str(source), str(packed), 'locked'], args.blender)
            output = np.load(packed)
    uv, corners = np.unique(output.reshape(-1, 2), axis=0, return_inverse=True)
    uv_regen.write_obj(args.output, points, uv, zip(faces + 1, corners.reshape(-1, 3) + 1))
    saved, polygons, ids, coords = metrics.load_obj(args.output)
    if not np.array_equal(faces, polygons) or not np.allclose(saved, points, rtol=0, atol=5.1e-7):
        raise ValueError('geometry changed')
    _, after = orient(vertices, mesh, subset, coords[ids], growth, False)
    report = dict(strand_faces=len(subset), root_fraction=args.root_fraction, before=before, after=after)
    if args.merge_rounds:
        report['merges'] = merges
    if args.fixed:
        report['placed_group_sizes'] = placed
    print(json.dumps(report), flush=True)
    report['metrics'] = panels.evaluate(args.output, points, faces)
    if args.report.exists():
        raise FileExistsError(args.report)
    write_json(args.report, report, indent=2)


if __name__ == '__main__':
    main()
