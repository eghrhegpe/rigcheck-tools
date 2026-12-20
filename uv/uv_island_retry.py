"""Retry only illegal UV islands on triangulated OBJ. Diagnostic output, never promotes assets."""
import argparse
from pathlib import Path
import sys
import tempfile
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import uv_auto_plan as plan
import uv_legalize as legal
import uv_injectivity as audit

panels = plan.cut.panels


def groups(f, ft):
    return audit.chart_groups_from_corners(f, ft, list(range(len(f))))


def bad_groups(v, uv, f, ft):
    return [ids for ids in groups(f, ft)
            if not legal.exact_legal(audit.audit_faces(v, uv, f, ft, ids, include_pairs=False))]


def batch(v, f, bad, work, blender):
    ids = np.concatenate(bad)
    owners = np.repeat(np.arange(len(bad)), list(map(len, bad)))
    keys, inverse = np.unique(f[ids] + owners[:, None] * len(v), return_inverse=True)
    src, dst = work / 'retry.npz', work / 'retry.npy'
    np.savez(src, verts=v[keys % len(v)], faces=inverse.reshape(-1, 3))
    plan.uv_regen.blender_script(panels.SCRIPT, [str(src), str(dst), 'join'], blender)
    return np.split(np.load(dst).astype(float), np.cumsum(list(map(len, bad)))[:-1])


def partition(v, f, layout):
    """Join longest continuous edges unless the union would reconnect an overlap."""
    n = len(f)
    owner = list(range(n))
    members = {i: {i} for i in owner}
    banned = [set() for _ in owner]
    records = [dict(face=i, pts=t) for i, t in enumerate(layout)]
    for i, j, _ in audit.find_overlaps(records)[0]:
        banned[i].add(j)
        banned[j].add(i)
    valid = np.linalg.det(layout[:, 1:] - layout[:, :1]) > 2e-12
    edges, adjacent = panels.metrics.build_edges(f)
    lengths = np.linalg.norm(v[edges[:, 0]] - v[edges[:, 1]], axis=1)
    for index in np.argsort(-lengths, kind='stable'):
        pair = adjacent[index]
        if len(pair) != 2:
            continue
        i, j = pair
        a, b = owner[i], owner[j]
        if a == b or not valid[i] or not valid[j] or not members[a].isdisjoint(banned[b]):
            continue
        u, w = edges[index]
        p, q = list(f[i]), list(f[j])
        if (p.index(u) - p.index(w)) % 3 == (q.index(u) - q.index(w)) % 3:
            continue
        if any(not np.array_equal(layout[i, p.index(x)], layout[j, q.index(x)]) for x in (u, w)):
            continue
        if len(members[a]) < len(members[b]):
            a, b = b, a
        for k in members[b]:
            owner[k] = a
        members[a].update(members.pop(b))
        banned[a].update(banned[b])
    return list(members.values())


def separate(v, f, layout, bad):
    labels = np.zeros(len(f), dtype=int)
    label = 0
    for ids in bad:
        for subset in partition(v, f[ids], layout[ids]):
            label += 1
            labels[np.asarray(ids)[sorted(subset)]] = label
    keys = np.column_stack((np.repeat(labels, 3), layout.reshape(-1, 2)))
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    return unique[:, 1:], inverse.reshape(-1, 3)


def retry(v, uv, f, ft, work, blender, preserve=False):
    bad = bad_groups(v, uv, f, ft)
    decisions = []
    area = panels.metrics.face_areas3(v, f)
    layout = uv[ft]
    if bad:
        for ids, trial in zip(bad, batch(v, f, bad, work, blender)):
            ok = panels.continuous(f[ids], trial) and panels.acceptable(area[ids], trial, 2.)
            if ok:
                old = layout[ids]
                weight = np.abs(np.linalg.det(old[:, 1:] - old[:, :1])).sum()
                scale = np.sqrt(weight / np.linalg.det(trial[:, 1:] - trial[:, :1]).sum())
                ok = np.isfinite(scale) and scale > 0
                if ok:
                    layout[ids] = (trial - trial.mean((0, 1))) * scale + old.mean((0, 1))
            decisions.append(dict(seed=int(ids[0]), faces=len(ids), rewrapped=bool(ok)))
    if preserve:
        uv, lookup = separate(v, f, layout, bad)
    else:
        uv, lookup = np.unique(layout.reshape(-1, 2), axis=0, return_inverse=True)
    uv, ft, stats = legal.repair_illegal_charts(v, uv, f, lookup.reshape(-1, 3))
    points, texture, mesh, corners, _ = legal.split_charts_to_seams(v, uv, f, ft, groups(f, ft))
    packed = plan.cut.pack(points, mesh.astype(int), texture[corners.astype(int)], work, blender)
    return packed, decisions, stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--report', type=Path, required=True)
    parser.add_argument('--preserve-long', action='store_true')
    parser.add_argument('--blender', default=plan.uv_regen.DEFAULT_BLENDER)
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
        packed, decisions, stats = retry(v, uv, f, ft, Path(tmp), args.blender, args.preserve_long)
    texture, indices = np.unique(packed.reshape(-1, 2), axis=0, return_inverse=True)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    legal.write_uv_obj_preserving(args.source, args.output, v, texture, f, indices.reshape(-1, 3), v, f)
    before = panels.evaluate(args.source, v, f)
    after = panels.evaluate(args.output, v, f)
    semantic = plan.quality.semantic_audit(*plan.core.load_obj(str(args.output)), res=2048)
    verdict, reasons = plan.uv_verdict.judge(plan.uv_verdict.read_part(str(args.output), 2048))
    report = dict(source=str(args.source), preserve_long=args.preserve_long, before=before, after=after, islands=decisions,
                  fallback=stats, geometry=verdict, semantic=semantic['semantic_verdict'],
                  reasons=reasons + semantic['reasons'])
    plan.write_json(args.report, report, indent=2)
    print(len(decisions), sum(row['rewrapped'] for row in decisions), verdict, report['semantic'], report['reasons'])
    return 0 if verdict in ('OK', 'SEAM_CLEAN') and report['semantic'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
