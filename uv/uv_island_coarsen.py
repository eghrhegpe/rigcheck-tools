"""Experimental adjacent island re-unwrapping on triangulated Y-up T-pose OBJ."""
import argparse
from collections import defaultdict
from pathlib import Path
import sys
import tempfile
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uv_island_retry as retry

panels = retry.panels
plan = retry.plan


def joined_mesh(f, layout, left, right, bridge=None):
    """Keep existing internal cuts. Weld only specified boundary vertices."""
    ids = left + right
    mesh = f[ids]
    owners = np.repeat([0, 1], [3 * len(left), 3 * len(right)])
    keys = np.column_stack((mesh.ravel(), owners, layout[ids].reshape(-1, 2)))
    if bridge is None:
        shared = np.intersect1d(f[left], f[right])
        keys[np.isin(keys[:, 0], shared), 1:] = 0
    else:
        for vertex in bridge:
            keys[keys[:, 0] == vertex, 1:] = 0
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    return unique[:, 0].astype(int), inverse.reshape(-1, 3)


def area(t):
    return np.abs(np.linalg.det(t[:, 1:] - t[:, :1])).sum()


def winding_ok(v, faces, trial):
    uv, ft = np.unique(trial.reshape(-1, 2), axis=0, return_inverse=True)
    result = retry.audit.audit_faces(v, uv, faces, ft.reshape(-1, 3), include_pairs=False)
    return retry.legal.exact_legal(result)


def merge(v, f, ft, uv, work, blender, rounds, limit):
    edges, adjacent = panels.metrics.build_edges(f)
    labels = panels.metrics.chart_id(f, ft, uv, edges, adjacent)
    parts, links = panels.adjacency(v, f)
    locked = parts == 'sleeve'
    for ids in plan.discover(v, f).values():
        locked[ids] = True
    protected = set(labels[locked])
    links = [(a, b, s) for a, b, s in links if labels[a] != labels[b]
             and labels[a] not in protected and labels[b] not in protected]
    edge_of = {tuple(sorted(pair)): edge for pair, edge in zip(adjacent, edges) if len(pair) == 2}
    members = defaultdict(list)
    for i, label in enumerate(labels):
        members[int(label)].append(i)
    next_id = len(members)
    layout = uv[ft].copy()
    weights = panels.metrics.face_areas3(v, f)
    history = []
    blocked = set()
    for step in range(rounds):
        pairs = list(panels.matching(labels, links, blocked))
        if not pairs:
            break
        best = {}
        for i, j, score in links:
            pair = tuple(sorted((labels[i], labels[j])))
            if pair not in best or best[pair][0] < score:
                best[pair] = score, edge_of[tuple(sorted((i, j)))]
        points, meshes, jobs = [], [], []
        offset = 0
        for pair in pairs:
            a, b = pair
            left, right = members[a], members[b]
            for bridge in (None, best[pair][1]):
                vertices, mesh = joined_mesh(f, layout, left, right, bridge)
                if bridge is not None and np.array_equal(mesh, jobs[-1][1]):
                    continue
                points.append(v[vertices])
                meshes.append(mesh + offset)
                offset += len(vertices)
                jobs.append((pair, mesh, left + right, bridge is not None))
        src, dst = work / 'batch.npz', work / 'batch.npy'
        np.savez(src, verts=np.concatenate(points), faces=np.concatenate(meshes))
        plan.uv_regen.blender_script(panels.SCRIPT, [str(src), str(dst), 'join'], blender)
        trials = np.load(dst).astype(float)
        offset = 0
        accepted = partial = rejected = 0
        for pair, mesh, ids, single in jobs:
            trial = trials[offset:offset + len(ids)]
            offset += len(ids)
            a, b = pair
            if a not in members:
                continue
            if not panels.continuous(mesh, trial) or not panels.acceptable(weights[ids], trial, limit):
                blocked.add(pair)
                continue
            if not winding_ok(v, f[ids], trial):
                rejected += 1
                blocked.add(pair)
                continue
            scale = np.sqrt(area(layout[ids]) / area(trial))
            if not np.isfinite(scale) or scale <= 0:
                blocked.add(pair)
                continue
            layout[ids] = (trial - trial.mean((0, 1))) * scale
            members.pop(a)
            members.pop(b)
            members[next_id] = ids
            labels[ids] = next_id
            next_id += 1
            accepted += 1
            partial += int(single)
        history.append(dict(pairs=len(pairs), accepted=accepted, single=partial, rejected_exact=rejected))
        print(step, history[-1], flush=True)
    keys = np.column_stack((np.repeat(labels, 3), layout.reshape(-1, 2)))
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    pts, tex, mesh, corners, _ = retry.legal.split_charts_to_seams(
        v, unique[:, 1:], f, inverse.reshape(-1, 3), list(members.values()))
    return plan.cut.pack(pts, mesh.astype(int), tex[corners.astype(int)], work, blender), history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--blender', default=plan.uv_regen.DEFAULT_BLENDER)
    parser.add_argument('--rounds', type=int, default=16)
    parser.add_argument('--limit', type=float, choices=(2., 2.5, 3.), default=2.)
    args = parser.parse_args()
    if args.output.exists() or args.report.exists() or args.report.suffix.lower() != '.json' or args.output.suffix.lower() != '.obj':
        parser.error('use fresh OBJ and JSON paths')
    v, uv, f, ft = plan.core.load_obj(str(args.source))
    if not len(f) or any(len(row) != 3 for row in f):
        parser.error('expected triangles')
    f, ft = f.astype(int), ft.astype(int)
    if ft.min() < 0 or ft.max() >= len(uv) or f.min() < 0 or f.max() >= len(v):
        parser.error('incomplete mesh or UV')
    with tempfile.TemporaryDirectory(prefix='island_retry_') as tmp:
        packed, decisions = merge(v, f, ft, uv, Path(tmp), args.blender, args.rounds, args.limit)
    texture, indices = np.unique(packed.reshape(-1, 2), axis=0, return_inverse=True)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    retry.legal.write_uv_obj(args.output, v, texture, f, indices.reshape(-1, 3))
    before = panels.evaluate(args.source, v, f)
    after = panels.evaluate(args.output, v, f)
    semantic = plan.quality.semantic_audit(*plan.core.load_obj(str(args.output)), res=2048)
    verdict, reasons = plan.uv_verdict.judge(plan.uv_verdict.read_part(str(args.output), 2048))
    report = dict(source=str(args.source), before=before, after=after, history=decisions,
                  limit=args.limit, geometry=verdict, semantic=semantic['semantic_verdict'],
                  reasons=reasons + semantic['reasons'])
    plan.write_json(args.report, report, indent=2)
    print(len(decisions), sum(row['accepted'] for row in decisions), verdict, report['semantic'], report['reasons'])
    return 0 if verdict in ('OK', 'SEAM_CLEAN') and report['semantic'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
