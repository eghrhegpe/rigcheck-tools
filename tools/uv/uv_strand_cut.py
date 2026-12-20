"""Plan longitudinal hair cuts directly from a Y-up, meter-scale T-pose OBJ."""
import argparse
from collections import defaultdict
import heapq
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uv_injectivity as audit
import uv_regen
import uv_params as _uv_params
from proc_io import write_json
import uv_seam_metrics as metrics
import uv_semantic_hair as hair
import uv_semantic_panels as panels
import uv_semantic_seam as seam
from core.topo import lazy_union_find


AXES = {'x': 0, 'y': 1, 'z': 2}

_LONGITUDINAL_DEFAULTS = {
    "bias": 1., "crease": .0, "axis": 1, "root_vertex": None,
}
_LONGITUDINAL_LEGACY_KEYS = ("bias", "crease", "axis", "root_vertex")
normalize_longitudinal_params = _uv_params.make_param_normalizer(
    _LONGITUDINAL_DEFAULTS, "longitudinal")

_REQUIRED = object()
_GENERATE_DEFAULTS = {
    "strength": _REQUIRED, "directory": _REQUIRED, "refine": False,
    "axis": 1, "root_vertices": None, "root_vertex": None, "root_fraction": .12,
}
_GENERATE_LEGACY_KEYS = (
    "strength", "directory", "refine", "axis", "root_vertices",
    "root_vertex", "root_fraction",
)
normalize_generate_params = _uv_params.make_param_normalizer(
    _GENERATE_DEFAULTS, "generate")


def axis_index(axis):
    if isinstance(axis, str):
        key = axis.lower()
        if key not in AXES:
            raise ValueError('axis must be x, y, or z')
        return AXES[key]
    value = int(axis)
    if value not in AXES.values():
        raise ValueError('axis must be 0, 1, or 2')
    return value


def longitudinal(points, faces, distance, growth, *legacy, **options):
    """Connect tips to a shared path, complete the cut graph via the dual tree and prune spurs.

    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    cfg = _uv_params.bind_legacy_options(
        normalize_longitudinal_params, _LONGITUDINAL_LEGACY_KEYS,
        legacy, options, "longitudinal")
    bias = cfg["bias"]
    crease = cfg["crease"]
    axis = cfg["axis"]
    root_vertex = cfg["root_vertex"]
    edges, adjacent = metrics.build_edges(faces)
    if any(len(pair) > 2 for pair in adjacent):
        raise ValueError('non-manifold edge in strand')
    normals = metrics.face_normals(points, faces)
    neighbors = defaultdict(list)
    costs = []
    for index, (edge, pair) in enumerate(zip(edges, adjacent)):
        left, right = edge
        vector = points[left] - points[right]
        length = np.linalg.norm(vector)
        alignment = np.mean([abs(vector @ growth[face]) for face in pair]) / max(length, 1e-12)
        fold = (1 - normals[pair[0]] @ normals[pair[1]]) / 2 if len(pair) == 2 else 0
        cost = length * (1 + bias * (1 - min(alignment, 1))) / (1 + crease * fold)
        if len(pair) == 1:
            cost = 0
        costs.append(cost)
        neighbors[left].append((right, index, cost))
        neighbors[right].append((left, index, cost))
    axis = axis_index(axis)
    if root_vertex is None:
        root = int(np.argmax(points[:, axis]))
    else:
        root = int(root_vertex)
        if not 0 <= root < len(points):
            raise ValueError('root_vertex outside selected strand')
    tips = {vertex for vertex, links in neighbors.items()
            if distance[vertex] > max(distance[other] for other, _, _ in links)}
    tips.add(root)
    guides = set()
    network = {root}
    for tip in sorted(tips, key=lambda vertex: (-distance[vertex], vertex)):
        if tip in network:
            continue
        seen = {tip: 0.}
        pending = [(0., tip)]
        previous = {}
        while pending:
            value, vertex = heapq.heappop(pending)
            if vertex in network:
                break
            if value != seen[vertex]:
                continue
            for other, index, cost in neighbors[vertex]:
                total = value + cost
                if total < seen.get(other, np.inf):
                    seen[other] = total
                    previous[other] = (vertex, index)
                    heapq.heappush(pending, (total, other))
        if vertex not in network:
            raise ValueError('strand must be connected')
        while vertex != tip:
            vertex, index = previous[vertex]
            guides.add(index)
            network.add(vertex)
    best = {root: 0.}
    queue = [(0., root)]
    parent = {}
    while queue:
        value, vertex = heapq.heappop(queue)
        if value != best[vertex]:
            continue
        for other, index, cost in neighbors[vertex]:
            total = value + (0 if index in guides else cost)
            if total < best.get(other, np.inf):
                best[other] = total
                parent[other] = index
                heapq.heappush(queue, (total, other))
    if len(best) != len(points):
        raise ValueError('strand must be connected')
    tree = set(parent.values())
    find, union, _ = lazy_union_find()
    cuts = set()
    for index in sorted(range(len(edges)), key=lambda key: (key in tree, -costs[key])):
        pair = adjacent[index]
        if len(pair) != 2 or find(pair[0]) == find(pair[1]):
            cuts.add(index)
        else:
            union(*pair)
    links = defaultdict(set)
    for index in cuts:
        for vertex in edges[index]:
            links[vertex].add(index)
    pending = list(links)
    while pending:
        vertex = pending.pop()
        if vertex in tips or len(links[vertex]) != 1:
            continue
        index = next(iter(links[vertex]))
        if len(adjacent[index]) != 2:
            continue
        cuts.remove(index)
        for endpoint in edges[index]:
            links[endpoint].remove(index)
            pending.append(endpoint)
    return [tuple(map(int, edges[index])) for index in sorted(cuts) if len(adjacent[index]) == 2]


ROTATIONS = np.deg2rad(np.arange(-180, 180))


def forward_masks(count, ids, radians, forward):
    """One bit per feasible degree of rotation, with margin for OBJ rounding."""
    masks = [(1 << len(ROTATIONS))-1] * count
    for i, angle in zip(ids, radians):
        if forward[i]:
            valid = np.cos(ROTATIONS + angle) > np.sin(np.deg2rad(.1))
            masks[i] = int.from_bytes(np.packbits(valid, bitorder='little').tobytes(), 'little')
    return masks


_CLUSTER_DEFAULTS = {"span": None, "forward": None}
_CLUSTER_LEGACY_KEYS = ("span", "forward")
normalize_cluster_params = _uv_params.make_param_normalizer(_CLUSTER_DEFAULTS, "cluster")


def cluster(points, faces, triangles, growth, strength, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _CLUSTER_LEGACY_KEYS]
    if bad:
        raise TypeError("cluster() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_CLUSTER_LEGACY_KEYS):
        raise TypeError("cluster() takes from 5 to 7 positional arguments but %d were given"
                        % (len(legacy) + 5))
    cfg = _uv_params.bind_legacy_options(
        normalize_cluster_params, _CLUSTER_LEGACY_KEYS, legacy, options, "cluster")
    span, forward = cfg["span"], cfg["forward"]
    """Merge adjacent faces by direction coherence per saved seam length, excluding overlaps."""
    edges, adjacent = metrics.build_edges(faces)
    graph = [defaultdict(float) for _ in faces]
    for edge, pair in zip(edges, adjacent):
        if len(pair) != 2:
            continue
        left, right = pair
        if all(np.array_equal(triangles[left, list(faces[left]).index(vertex)],
                              triangles[right, list(faces[right]).index(vertex)]) for vertex in edge):
            length = np.linalg.norm(points[edge[0]] - points[edge[1]])
            if length == 0:
                raise ValueError('zero length mesh edge')
            graph[left][right] += length
            graph[right][left] += length
    records = [dict(pts=triangle, face=index) for index, triangle in enumerate(triangles)]
    conflicts = [set() for _ in faces]
    overlaps = audit.find_overlaps(records)[0]
    if len(overlaps) >= 100000:
        raise ValueError('overlap audit saturated')
    for left, right, _ in overlaps:
        conflicts[left].add(right)
        conflicts[right].add(left)
    ids, radians, weights = hair.angles(points, faces, np.arange(len(faces)), triangles, growth)
    vectors = np.zeros(len(faces), complex)
    vectors[ids] = np.exp(1j * radians) * weights
    groups = [{index} for index in range(len(faces))]
    queue = []

    masks = forward_masks(len(faces), ids, radians, forward) if forward is not None else None

    def push(left, right):
        if masks is not None and not (masks[left] & masks[right]):
            return
        if conflicts[left].isdisjoint(groups[right]):
            loss = abs(vectors[left]) + abs(vectors[right]) - abs(vectors[left] + vectors[right])
            heapq.heappush(queue, (loss / graph[left][right], left, right, len(groups[left]), len(groups[right])))

    for left, neighbors in enumerate(graph):
        for right in neighbors:
            if right > left:
                push(left, right)
    limit = (np.ptp(points[:, 1]) if span is None else span) / strength
    while queue:
        cost, left, right, size_left, size_right = heapq.heappop(queue)
        if cost > limit:
            break
        if size_left != len(groups[left]) or size_right != len(groups[right]):
            continue
        if size_left < size_right:
            left, right = right, left
        if masks is not None:
            masks[left] &= masks[right]
        groups[left].update(groups[right])
        groups[right].clear()
        conflicts[left].update(conflicts[right])
        vectors[left] += vectors[right]
        del graph[left][right]
        for other, length in graph[right].items():
            if other == left:
                continue
            del graph[other][right]
            graph[other][left] += length
            graph[left][other] += length
        graph[right].clear()
        for other in graph[left]:
            push(left, other)
    labels = np.empty(len(faces), int)
    count = 0
    for group in groups:
        if group:
            labels[list(group)] = count
            count += 1
    return labels, sum(sum(row.values()) for row in graph) / 2


_ALIGN_DEFAULTS = {"forward": None}
_ALIGN_LEGACY_KEYS = ("forward",)
normalize_align_params = _uv_params.make_param_normalizer(_ALIGN_DEFAULTS, "align")


def align(points, faces, triangles, labels, growth, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _ALIGN_LEGACY_KEYS]
    if bad:
        raise TypeError("align() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_ALIGN_LEGACY_KEYS):
        raise TypeError("align() takes from 5 to 6 positional arguments but %d were given"
                        % (len(legacy) + 5))
    cfg = _uv_params.bind_legacy_options(
        normalize_align_params, _ALIGN_LEGACY_KEYS, legacy, options, "align")
    forward = cfg["forward"]
    ids, radians, weights = hair.angles(points, faces, np.arange(len(faces)), triangles, growth)
    rotated = triangles.copy()
    errors = radians.copy()
    for label in np.unique(labels):
        group = labels == label
        selected = group[ids]
        angle = -np.angle(np.sum(weights[selected] * np.exp(1j*radians[selected])))
        if forward is not None:
            guarded = radians[selected & forward[ids]]
            feasible = ROTATIONS[np.all(np.cos(ROTATIONS[:, None] + guarded) > np.sin(np.deg2rad(.1)), axis=1)]
            if not len(feasible):
                raise ValueError('no common forward rotation')
            angle = feasible[np.argmax(np.cos(feasible-angle))]
        errors[selected] += angle
        cosine, sine = np.cos(angle), np.sin(angle)
        rotated[group] = triangles[group] @ np.array([[cosine, sine], [-sine, cosine]])
        rotated[group] -= rotated[group].min((0, 1))
        rotated[group] += [1.1*(label%8), 1.1*(label//8)]
    return rotated, hair.stats(errors, weights)


def unfold(points, faces, cuts, blender, path):
    path = str(path)
    seam.run_blender_lscm_unwrap(points, faces, cuts, path, method='MINIMUM_STRETCH',
                                 blender=blender, pack=False)
    vertices, mesh, lookup, uv = metrics.load_obj(path)
    if not np.allclose(vertices[mesh], points[faces], atol=5.1e-7, rtol=0):
        raise ValueError('unwrap changed geometry')
    triangles = uv[lookup]
    if not np.isfinite(triangles).all() or np.any(np.linalg.det(triangles[:, 1:] - triangles[:, :1]) <= 0):
        raise ValueError('invalid, inverted or collapsed UV triangle')
    return triangles


def generate(points, faces, blender, bias, crease, *legacy, **options):
    """Unwrap one strand. Axis and root seeds default to the original Y-up hair path.

    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    cfg = _uv_params.bind_legacy_options(
        normalize_generate_params, _GENERATE_LEGACY_KEYS, legacy, options, "generate")
    if cfg["strength"] is _REQUIRED:
        raise TypeError("generate() missing required argument: 'strength'")
    if cfg["directory"] is _REQUIRED:
        raise TypeError("generate() missing required argument: 'directory'")
    strength = cfg["strength"]
    directory = cfg["directory"]
    refine = cfg["refine"]
    axis = cfg["axis"]
    root_vertices = cfg["root_vertices"]
    root_vertex = cfg["root_vertex"]
    root_fraction = cfg["root_fraction"]
    axis = axis_index(axis)
    if not 0 < root_fraction < 1:
        raise ValueError('root_fraction must be between 0 and 1')
    domain = np.arange(len(faces))
    span = np.ptp(points[:, axis])
    if span <= 0:
        raise ValueError('selected strand has no span on its axis')
    if root_vertices is not None:
        root_vertices = sorted({int(value) for value in root_vertices})
        if not root_vertices:
            raise ValueError('root_vertices must not be empty')
    distance, growth, _, _, seeds = hair.direction.build_growth_field(
        points, faces, domain, root_vertex_ids=root_vertices, axis=axis,
        top_frac=root_fraction * span)
    if root_vertex is None and root_vertices:
        local = np.asarray(root_vertices, dtype=int)
        center = points[local].mean(0)
        root_vertex = int(local[np.argmin(np.linalg.norm(points[local] - center, axis=1))])
    cuts = longitudinal(points, faces, distance, growth, bias, crease,
                        axis=axis, root_vertex=root_vertex)
    triangles = unfold(points, faces, cuts, blender, directory / 'unwrapped.obj')
    labels, extra = cluster(points, faces, triangles, growth, strength, span=span)
    if refine:
        edges, adjacent = metrics.build_edges(faces)
        borders = {tuple(edge) for edge, pair in zip(edges, adjacent)
                   if len(pair) == 2 and labels[pair[0]] != labels[pair[1]]}
        triangles = unfold(points, faces, sorted(set(cuts) | borders), blender, directory / 'refined.obj')
        labels, additional = cluster(points, faces, triangles, growth, strength, span=span)
        extra += additional
    aligned, _ = align(points, faces, triangles, labels, growth)
    return aligned, growth, dict(seeds=len(seeds), guide_edges=len(cuts),
                                 guide_mm=1000 * sum(np.linalg.norm(points[left] - points[right])
                                                     for left, right in cuts),
                                 extra_mm=1000 * extra, axis=axis,
                                 root_fraction=root_fraction, root_seeds=len(seeds))


def pack(points, faces, triangles, directory, blender):
    source = directory / 'pack.npz'
    packed = directory / 'out.npy'
    np.savez(source, verts=points, faces=faces, uv=triangles)
    uv_regen.blender_script(panels.SCRIPT, [str(source), str(packed), 'locked'], blender)
    return np.load(packed)


def score(points, faces, triangles, growth):
    uv, lookup = np.unique(triangles.reshape(-1, 2), axis=0, return_inverse=True)
    lookup = lookup.reshape(-1, 3)
    report, _, _ = metrics.measure(points[:, [2, 1, 0]] * [-1000, 1000, 1000], faces, uv, lookup)
    check = audit.audit_faces(points, uv, faces.tolist(), lookup.tolist(), include_pairs=False)
    for key in ('overlap_pairs', 'degenerate_triangles', 'canonical_flipped_faces', 'flipped_faces'):
        report[key] = check[key]
    _, radians, weights = hair.angles(points, faces, np.arange(len(faces)), triangles, growth)
    report.update(hair.stats(radians, weights))
    return report


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('white', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--atlas', type=Path, help='optional matching full OBJ for the other body parts only')
    parser.add_argument('--seed-face', type=int)
    parser.add_argument('--bias', type=float, default=1.)
    parser.add_argument('--crease', type=float, default=0.)
    parser.add_argument('--strength', type=float, default=16.)
    parser.add_argument('--refine', action='store_true', help='re-solve after separating overlaps and divergent branches')
    parser.add_argument('--axis', choices=tuple(AXES), default='y',
                        help='long axis of the selected part; default y')
    parser.add_argument('--root-fraction', type=float, default=.12,
                        help='root band as a fraction of the selected span; default 0.12')
    parser.add_argument('--root-vertices', type=int, nargs='+',
                        help='zero-based OBJ vertex indices used as root seeds')
    parser.add_argument('--root-vertex', type=int,
                        help='zero-based OBJ vertex index to anchor the cut tree')
    parser.add_argument('--blender', default=uv_regen.DEFAULT_BLENDER)
    args = parser.parse_args(argv)
    if args.output.exists() or args.report.exists() or args.output.resolve() == args.report.resolve():
        parser.error('provide fresh, distinct output paths')
    if not np.isfinite([args.bias, args.crease, args.strength]).all() or min(args.bias, args.crease) < 0 or args.strength <= 0:
        parser.error('use nonnegative costs and positive strength')
    if not 0 < args.root_fraction < 1:
        parser.error('--root-fraction must be between 0 and 1')
    return parser, args


def _load_strand(parser, args):
    vertices, _, raw = uv_regen.read_obj(args.white)
    mesh = np.array([item[0] for item in raw], dtype=int) - 1
    if not mesh.size or mesh.min() < 0 or mesh.max() >= len(vertices):
        parser.error('positive OBJ indices required')
    subset = hair.strand(vertices, mesh, args.seed_face)
    used, inverse = np.unique(mesh[subset], return_inverse=True)
    local_vertices = {int(vertex): index for index, vertex in enumerate(used)}
    root_vertices = None
    if args.root_vertices:
        missing = [vertex for vertex in args.root_vertices if vertex not in local_vertices]
        if missing:
            parser.error('--root-vertices outside selected strand: %s' % missing[:5])
        root_vertices = [local_vertices[vertex] for vertex in args.root_vertices]
    root_vertex = None
    if args.root_vertex is not None:
        if args.root_vertex not in local_vertices:
            parser.error('--root-vertex outside selected strand: %s' % args.root_vertex)
        root_vertex = local_vertices[args.root_vertex]
    return dict(vertices=vertices, mesh=mesh, subset=subset,
                points=vertices[used], faces=inverse.reshape(-1, 3),
                root_vertices=root_vertices, root_vertex=root_vertex)


def _tri_area(triangles):
    return abs(np.linalg.det(triangles[:, 1:] - triangles[:, :1])).sum() / 2


def _apply_atlas(parser, args, ctx, aligned):
    target, polygons = ctx['points'], ctx['faces']
    if not args.atlas:
        return target, polygons, aligned
    vertices, mesh = ctx['vertices'], ctx['mesh']
    saved, original, lookup, uv = metrics.load_obj(args.atlas)
    if (not np.array_equal(mesh, original) or not np.array_equal(vertices, saved)
            or lookup.min() < 0 or lookup.max() >= len(uv) or not np.isfinite(uv).all()):
        parser.error('atlas must match the input geometry and contain complete UVs')
    target, polygons = vertices, mesh
    layout = uv[lookup]
    subset = ctx['subset']
    rest = np.ones(len(mesh), dtype=bool)
    rest[subset] = False
    world = metrics.face_areas3(vertices, mesh)
    if not rest.any() or world[rest].sum() <= 0 or _tri_area(layout[rest]) <= 0:
        parser.error('atlas must have textured faces outside the strand')
    scale = np.sqrt(_tri_area(layout[rest]) / world[rest].sum()
                    * world[subset].sum() / _tri_area(aligned))
    layout[subset] = aligned * scale + 2
    return target, polygons, layout


def _export_and_score(args, ctx, aligned, growth, directory):
    target, polygons = ctx['target'], ctx['polygons']
    output = pack(target, polygons, aligned, directory, args.blender)
    uv, corners = np.unique(output.reshape(-1, 2), axis=0, return_inverse=True)
    candidate = directory / 'export.obj'
    uv_regen.write_obj(candidate, target, uv, zip(polygons + 1, corners.reshape(-1, 3) + 1))
    saved, original, lookup, uv = metrics.load_obj(candidate)
    if not np.array_equal(polygons, original) or not np.allclose(target, saved, atol=5.1e-7, rtol=0):
        raise ValueError('export changed geometry')
    triangles = uv[lookup[ctx['subset']] if args.atlas else lookup]
    report = score(ctx['points'], ctx['faces'], triangles, growth)
    if any(report[key] for key in ('overlap_pairs', 'degenerate_triangles', 'flipped_faces', 'canonical_flipped_faces')):
        raise ValueError('strand failed export audit: ' + str(report))
    return candidate, report


def main(argv=None):
    parser, args = _parse_args(argv)
    ctx = _load_strand(parser, args)
    with tempfile.TemporaryDirectory(prefix='strand_cut_') as temporary:
        directory = Path(temporary)
        aligned, growth, plan = generate(ctx['points'], ctx['faces'], args.blender,
                                         args.bias, args.crease, args.strength,
                                         directory, args.refine, axis=AXES[args.axis],
                                         root_vertices=ctx['root_vertices'],
                                         root_vertex=ctx['root_vertex'],
                                         root_fraction=args.root_fraction)
        target, polygons, aligned = _apply_atlas(parser, args, ctx, aligned)
        ctx['target'], ctx['polygons'] = target, polygons
        candidate, report = _export_and_score(args, ctx, aligned, growth, directory)
        result = dict(plan=plan, strand=report, bias=args.bias, crease=args.crease,
                      strength=args.strength, refine=args.refine)
        if args.atlas:
            result['whole'] = panels.evaluate(candidate, target, polygons)
        with args.output.open('xb') as stream:
            stream.write(candidate.read_bytes())
        if args.report.exists():
            raise FileExistsError(args.report)
        write_json(args.report, result, indent=2)
        print(json.dumps(result))


if __name__ == '__main__':
    main()
