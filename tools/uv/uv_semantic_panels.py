"""Geometry-only T-pose UV experiment. Y up, +X front, Z across arms."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys
import tempfile

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uv_seam_metrics as metrics
import uv_injectivity as audit
import uv_regen
from proc_io import write_json
import uv_semantic_seam as seam
from core.topo import components
from tools.uv.uv_part_regions import regions


def adjacency(vertices, faces, semantic=True):
    edges, adjacent = metrics.build_edges(faces)
    parts, hidden = regions(vertices, faces, adjacent)
    if not semantic:
        hidden[:] = False
    visible, _ = metrics.visible_faces(vertices[:, [2, 1, 0]] * [-1, 1, 1], faces)
    normals = metrics.face_normals(vertices, faces)
    links = []
    for edge, pair in zip(edges, adjacent):
        if len(pair) != 2:
            continue
        left, right = pair
        if semantic and parts[left] != parts[right]:
            continue
        length = np.linalg.norm(vertices[edge[0]] - vertices[edge[1]])
        weight = 1 + 3 * int(visible[left] and visible[right])
        if hidden[left] and hidden[right]:
            weight *= .12
        score = length * weight * max(.02, 1 + normals[left] @ normals[right])
        links.append((left, right, score))
    return parts, links


def matching(labels, links, blocked):
    scores = Counter()
    for left, right, score in links:
        pair = tuple(sorted((int(labels[left]), int(labels[right]))))
        if pair[0] != pair[1] and pair not in blocked:
            scores[pair] += score
    taken = set()
    for pair, _ in scores.most_common():
        if taken.isdisjoint(pair):
            taken.update(pair)
            yield pair


def continuous(mesh, triangles):
    _, first, inverse = np.unique(mesh.ravel(), return_index=True, return_inverse=True)
    corners = triangles.reshape(-1, 2)
    return np.array_equal(corners, corners[first][inverse])


def rejection_reason(world_area, triangles, limit):
    if not np.isfinite(triangles).all():
        return 'nonfinite'
    signed = np.linalg.det(triangles[:, 1:] - triangles[:, :1])
    if signed.min() <= 1e-14 or world_area.min() <= 0:
        return 'orientation_or_zero_area'
    ratio = world_area / signed
    ratio /= np.median(ratio)
    stretch = np.maximum(ratio, 1 / ratio)
    if stretch.max() > 3 * limit or np.percentile(stretch, 95) > limit:
        return 'area_ratio'
    records = [dict(pts=triangle, face=index) for index, triangle in enumerate(triangles)]
    return 'overlap' if audit.find_overlaps(records, max_pairs=1)[0] else None


def acceptable(world_area, triangles, limit):
    return rejection_reason(world_area, triangles, limit) is None


SCRIPT = """
import bpy, numpy as np, sys
source, dest, mode = sys.argv[-3:]
data = np.load(source)
bpy.ops.wm.read_factory_settings(use_empty=True)
mesh = bpy.data.meshes.new('UV')
mesh.from_pydata(data['verts'].tolist(), [], data['faces'].tolist())
mesh.update()
obj = bpy.data.objects.new('UV', mesh)
bpy.context.collection.objects.link(obj)
obj.select_set(True)
bpy.context.view_layer.objects.active = obj
if mode in ('pack', 'locked'):
    layer = mesh.uv_layers.new()
    layer.data.foreach_set('uv', data['uv'].astype('f').ravel())
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
bpy.context.scene.tool_settings.use_uv_select_sync = True
if mode == 'seed':
    bpy.ops.uv.smart_project(angle_limit=1.1519, island_margin=.02, correct_aspect=True, scale_to_bounds=False)
elif mode == 'join':
    bpy.ops.uv.unwrap(method='ANGLE_BASED', margin=.001)
else:
    if mode == 'pack':
        bpy.ops.uv.average_islands_scale()
    bpy.ops.uv.pack_islands(rotate=mode != 'locked', margin=.002)
bpy.ops.object.mode_set(mode='OBJECT')
if not np.array_equal([loop.vertex_index for loop in mesh.loops], data['faces'].ravel()):
    raise ValueError('geometry changed during unwrap')
values = np.empty(len(mesh.loops)*2, dtype='f')
mesh.uv_layers.active.data.foreach_get('uv', values)
np.save(dest, values.reshape(-1,3,2))
"""


def _sleeve_patch(vertices, faces, parts, depth, side):
    region = np.flatnonzero((parts == 'sleeve') & (side * depth > 0))
    if len(region) < 32:
        return None
    distance = side * depth[region]
    subset = region[distance < distance.min() + .94 * np.ptp(distance)]
    if len(subset) < 32:
        return None
    used, inverse = np.unique(faces[subset], return_inverse=True)
    local = inverse.reshape(-1, 3)
    points = vertices[used]
    counts, _, boundary = seam.edge_info(local)
    loops = seam.boundary_loops(points, boundary)
    if len(loops) != 2 or max(counts.values()) > 2:
        return None
    coefficients, _ = seam.fit_axis_centerline(points, 2, (0, 1))
    theta = seam.axis_theta_fn(points, coefficients, 2, (0, 1))
    _, sizes = components(len(subset), [pair for pair in metrics.build_edges(local)[1] if len(pair) == 2])
    if len(sizes) != 1:
        return None
    return subset, points, local, loops, theta


def _sleeve_costs(ctx, subset, trial):
    selected = set(subset)
    costs = np.zeros((2, 2))
    for edge, pair in zip(ctx['edges'], ctx['adjacent']):
        if len(pair) != 2 or selected.isdisjoint(pair):
            continue
        left, right = pair
        corners = [(list(ctx['faces'][left]).index(vertex),
                    list(ctx['faces'][right]).index(vertex)) for vertex in edge]
        length = np.linalg.norm(ctx['vertices'][edge[0]] - ctx['vertices'][edge[1]])
        for index, layout in enumerate((ctx['texture'], trial)):
            if any(not np.array_equal(layout[left, first], layout[right, second])
                   for first, second in corners):
                costs[index, 0] += length
                if ctx['visible'][left] and ctx['visible'][right]:
                    costs[index, 1] += length
    return costs


def sleeve_trials(vertices, faces, parts, texture, blender, limit, directory):
    center = (vertices[:, 2].max() + vertices[:, 2].min()) / 2
    depth = vertices[faces, 2].mean(1) - center
    visible, _ = metrics.visible_faces(vertices[:, [2, 1, 0]] * [-1, 1, 1], faces)
    edges, adjacent = metrics.build_edges(faces)
    ctx = dict(vertices=vertices, faces=faces, texture=texture,
               edges=edges, adjacent=adjacent, visible=visible)
    decisions = []
    for side in (-1, 1):
        patch = _sleeve_patch(vertices, faces, parts, depth, side)
        if patch is None:
            continue
        subset, points, local, loops, theta = patch
        cuts, _ = seam.tube_seam(points, local, *loops, theta, -np.pi / 2)
        target = str(Path(directory) / f'sleeve{side}.obj')
        seam.run_blender_lscm_unwrap(points, local, cuts, target, blender=blender)
        exported, polygons, lookup, uv = metrics.load_obj(target)
        if not np.allclose(exported[polygons], points[local], atol=1e-6, rtol=0):
            raise ValueError('sleeve corner order changed')
        candidate = uv[lookup]
        if not acceptable(metrics.face_areas3(points, local), candidate, limit):
            decisions.append(dict(side=side, accepted=False, reason='quality'))
            continue
        trial = texture.copy()
        trial[subset] = candidate + [texture.max() + 2, 0]
        costs = _sleeve_costs(ctx, subset, trial)
        accepted = bool(costs[1, 0] < costs[0, 0] and costs[1, 1] <= costs[0, 1])
        decisions.append(dict(side=side, accepted=accepted, before_after=costs.tolist()))
        if accepted:
            texture[subset] = trial[subset]
    return decisions


def _run_trial(ctx, mode, points, polygons, texture=None):
    source = ctx['source']
    target = source.with_suffix('.npy')
    np.savez(source, verts=points, faces=polygons, uv=texture)
    uv_regen.blender_script(SCRIPT, [str(source), str(target), mode], ctx['blender'])
    result = np.load(target).astype(float)
    target.unlink()
    return result


def unwrap(vertices, faces, blender, rounds, limit, semantic=True, sleeves=False):
    parts, links = adjacency(vertices, faces, semantic)
    area = metrics.face_areas3(vertices, faces)
    history = []
    with tempfile.TemporaryDirectory(prefix='uv_panels_') as directory:
        ctx = dict(source=Path(directory) / 'mesh.npz', blender=blender)
        texture = _run_trial(ctx, 'seed', vertices, faces)
        uv, corners = np.unique(texture.reshape(-1, 2), axis=0, return_inverse=True)
        labels = metrics.chart_id(faces, corners.reshape(-1, 3), uv, *metrics.build_edges(faces))
        blocked = set()
        next_id = int(labels.max()) + 1
        for step in range(rounds):
            members = defaultdict(list)
            for index, label in enumerate(labels):
                members[label].append(index)
            pairs = list(matching(labels, links, blocked))
            if not pairs:
                break
            batches = [members[left] + members[right] for left, right in pairs]
            ordered = np.concatenate(batches)
            owners = np.repeat(np.arange(len(pairs)), list(map(len, batches)))
            keys = faces[ordered] + owners[:, None] * len(vertices)
            unique, inverse = np.unique(keys, return_inverse=True)
            trial = _run_trial(ctx, 'join', vertices[unique % len(vertices)], inverse.reshape(-1, 3))
            accepted = Counter()
            start = 0
            for pair, subset in zip(pairs, batches):
                candidate = trial[start:start + len(subset)]
                start += len(subset)
                if not continuous(faces[subset], candidate) or not acceptable(area[subset], candidate, limit):
                    blocked.add(pair)
                    continue
                texture[subset] = candidate
                labels[subset] = next_id
                next_id += 1
                accepted[str(parts[subset[0]])] += 1
            history.append(dict(attempts=len(pairs), accepted=dict(accepted)))
            print(step + 1, history[-1], flush=True)
        if sleeves:
            decisions = sleeve_trials(vertices, faces, parts, texture, blender, limit, directory)
            history.append(dict(sleeves=decisions))
        output = _run_trial(ctx, 'pack', vertices, faces, texture)
    return output, history, dict(Counter(parts.tolist()))


def evaluate(path, vertices, faces):
    points, mesh, lookup, texture = metrics.load_obj(path)
    if not np.array_equal(mesh, faces) or not np.allclose(points, vertices, rtol=0, atol=5.1e-7):
        raise ValueError('export changed geometry')
    parts, _ = regions(points, mesh, metrics.build_edges(mesh)[1])
    front = points[:, [2, 1, 0]] * [-1000, 1000, 1000]
    report, labels, _ = metrics.measure(front, mesh, texture, lookup)
    report['regions'] = {key: len(set(labels[parts == key])) for key in sorted(set(parts.tolist()))}
    check = audit.audit_faces(points, texture, mesh.tolist(), lookup.tolist(), include_pairs=False)
    for key in ('overlap_pairs', 'degenerate_triangles', 'canonical_flipped_faces', 'flipped_faces'):
        report[key] = check[key]
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--rounds', type=int, default=6)
    parser.add_argument('--sleeves', action='store_true', help='try an underarm seam including both end boundaries')
    parser.add_argument('--geometry-only', action='store_true', help='disable region boundaries and hidden-side preferences')
    parser.add_argument('--limit', type=float, default=2.0)
    parser.add_argument('--blender', default=uv_regen.DEFAULT_BLENDER)
    parser.add_argument('--report', type=Path, help='audit exported OBJ; assumes geometry in meters')
    args = parser.parse_args()
    if args.output.exists() or args.rounds < 0 or not np.isfinite(args.limit) or args.limit < 1:
        parser.error('use a fresh output path, nonnegative rounds and a finite limit >= 1')
    if args.report and (args.report.exists() or args.report.resolve() == args.output.resolve()):
        parser.error('use a distinct fresh report path')
    vertices, _, raw = uv_regen.read_obj(args.source)
    faces = np.array([item[0] for item in raw], dtype=int) - 1
    if not len(faces) or faces.min() < 0 or faces.max() >= len(vertices):
        parser.error('requires positive, in-range OBJ indices')
    if args.geometry_only and args.sleeves:
        parser.error('sleeve trials require semantic mode')
    result, history, parts = unwrap(vertices, faces, args.blender, args.rounds, args.limit,
                                    not args.geometry_only, args.sleeves)
    uv, corners = np.unique(result.reshape(-1, 2), axis=0, return_inverse=True)
    uv_regen.write_obj(args.output, vertices, uv, zip(faces + 1, corners.reshape(-1, 3) + 1))
    summary = dict(parts=parts, history=history, faces=len(faces),
                   semantic=not args.geometry_only, limit=args.limit)
    if args.report:
        summary['metrics'] = evaluate(args.output, vertices, faces)
        if args.report.exists():
            raise FileExistsError(args.report)
        write_json(args.report, summary, indent=2)
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
