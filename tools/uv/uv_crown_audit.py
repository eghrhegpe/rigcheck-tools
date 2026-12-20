"""Cross-model witness for crown relocation: slit preconditions plus rescue ledger."""
import argparse
import json
from pathlib import Path

import numpy as np
if __package__:
    from . import uv_island_coarsen as c
else:
    import uv_island_coarsen as c

from proc_io import write_json

m = c.panels.metrics


def _vertices(faces, layout):
    """Mesh corner index -> 3D vertex id for the compacted (face, uv) mesh."""
    keys = np.column_stack((faces.ravel(), layout.reshape(-1, 2)))
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    first = np.empty(len(unique), int)
    first[inverse] = np.arange(len(inverse))
    return faces.reshape(-1)[first]


def structure(vertices, faces, layout, labels, cap):
    """Weldable internal slits per crown chart: the precondition for relocation."""
    charts = paths = 0
    length = 0.
    for chart in np.unique(labels[cap]):
        ids = np.flatnonzero(labels == chart)
        if len(ids) < 3:
            continue
        found = list(c.slit_candidates(faces[ids], layout[ids], paths_only=True))
        if not found:
            continue
        charts += 1
        paths += len(found)
        vert = _vertices(faces[ids], layout[ids])
        for path in found:
            length += float(np.linalg.norm(np.diff(vertices[vert[[node[0] for node in path]]],
                                                  axis=0), axis=1).sum())
    return dict(cap_faces=int(len(cap)), cap_charts=int(len(np.unique(labels[cap]))),
                slit_charts=charts, slit_paths=paths, slit_mm=round(length * 1000, 1))


def read(path):
    """Compact OBJ -> vertices, faces, per-face UV, UV island labels, crown faces."""
    vertices, faces, texture, uv = m.load_obj(path)
    if not len(uv):
        raise ValueError('no UV layer')
    roots, _ = m.up.uv_topo_face_labels((faces + 1).tolist(), (texture + 1).tolist(),
                                        uv.tolist(), len(vertices))
    order = {root: i for i, root in enumerate(dict.fromkeys(roots))}
    labels = np.asarray([order[root] for root in roots], dtype=int)
    cap = c.plan.discover(vertices, faces).get('cap', np.empty(0, int))
    return vertices, faces, uv[texture], labels, cap


def atlas(path):
    """Relocation precondition of one atlas: weldable internal slits in the crown."""
    return structure(*read(path))


def _crown_chart_links(faces, labels, cap, limit):
    """收集相邻 crown chart 对及其共享边，按共享边数降序截断到 limit 对。"""
    edges, adjacent = m.build_edges(faces)
    paid = {tuple(sorted(e)) for e, q in zip(edges, adjacent) if len(q) == 2}
    owner = {label: np.flatnonzero(labels == label) for label in np.unique(labels[cap])}
    links = {}
    for edge, pair in zip(edges, adjacent):
        if len(pair) != 2 or tuple(sorted(edge)) not in paid:
            continue
        a, b = sorted((labels[pair[0]], labels[pair[1]]))
        if a != b and a in owner and b in owner:
            links.setdefault((a, b), []).append(edge)
    ordered = sorted(links.items(), key=lambda kv: -len(kv[1]))[:limit]
    return paid, owner, ordered


def _shared_length_mm(vertices, shared):
    """共享边列表的 3D 总长度（毫米，保留 1 位小数）。"""
    return round(float(np.linalg.norm(np.diff(vertices[shared], axis=1)[:, 0],
                                      axis=1).sum()) * 1000, 1)


def _weld_pair_trial(ctx, a, b, shared):
    """对一个相邻 crown chart 对执行试焊并返回解剖行；不满足前置条件时返回 None。"""
    cut, hair = ctx["cut"], ctx["hair"]
    vertices, faces, layout, field, owner = (ctx["vertices"], ctx["faces"], ctx["layout"],
                                             ctx["field"], ctx["owner"])
    ids = np.sort(np.concatenate((owner[a], owner[b])))
    old = layout[ids]
    if np.any(np.linalg.det(old[:, 1:] - old[:, :1]) <= 1e-14):
        return None
    mesh, ee, cc = cut.network(faces[ids], old, ctx["paid"])
    keep = np.flatnonzero([tuple(sorted(e)) in {tuple(sorted(e)) for e in shared} for e in ee])
    if not keep.size:
        return None
    row = dict(charts=[int(a), int(b)], faces=int(len(ids)), shared=int(keep.size),
               shared_mm=_shared_length_mm(vertices, shared))
    try:
        samples, initial, weights = hair.angles(vertices, faces, ids, layout, field)
        top = cut.join(mesh, [tuple(sorted(mesh.ravel()[cc[j, side]])) for j in keep for side in (0, 1)])
        flow = np.zeros((len(ids), 2))
        forward = abs(initial) <= np.pi / 2
        flow[np.searchsorted(ids, samples[forward])] = np.stack(
            (np.sin(initial[forward]), -np.cos(initial[forward])), axis=1)
        trial = c.local_weld(top, old, rings=16, arap=True, growth_uv=flow)
        _, current, after_weights = hair.angles(vertices, faces[ids], np.arange(len(ids)), trial,
                                                {k: field[i] for k, i in enumerate(ids)})
        if current.shape != initial.shape:
            row['reason'] = 'samples changed'
            return row
        turn = abs(np.angle(np.exp(1j * (current - initial))))
        before = hair.stats(initial, weights)
        after = hair.stats(current, after_weights)
        peak = int(np.argmax(turn))
        row.update(max_turn_deg=round(float(np.degrees(turn[peak])), 2),
                   error_before_deg=round(before['error_deg'], 2),
                   error_after_deg=round(after['error_deg'], 2),
                   rev90_before=round(before['rev90'], 4), rev90_after=round(after['rev90'], 4),
                   peak_reversed=bool(abs(initial[peak]) > np.pi / 2),
                   reversed_before=int(np.sum(abs(initial) > np.pi / 2)),
                   new_reverse=int(np.sum((abs(initial) <= np.pi / 2) & (abs(current) > np.pi / 2))),
                   blocked=bool(not c.root_turn_ok(initial, current)),
                   reason=None)
    except (ValueError, np.linalg.LinAlgError) as exc:
        row['reason'] = str(exc)
    return row


def _anatomy_summary(rows):
    blocked = [row for row in rows if row.get('blocked')]
    return dict(pairs=len(rows), blocked=len(blocked),
                blocked_reversed=sum(1 for row in blocked if row.get('peak_reversed')),
                reversed_faces=sum(row.get('reversed_before', 0) for row in rows),
                median_turn_deg=round(float(np.median([row['max_turn_deg'] for row in blocked])), 2)
                if blocked else None, rows=rows)


def weld_anatomy(vertices, faces, layout, labels, cap, **opts):
    """Weld every adjacent crown-chart pair and read what the direction guard sees.

    Needs no pre-existing internal slit, so it runs on any atlas: it answers
    'would a weld be blocked, and is the worst-turning face already reversed today'.
    选项 limit（默认 12）走关键字；未知选项抛 TypeError。
    """
    extra = set(opts) - {"limit"}
    if extra:
        raise TypeError("weld_anatomy() unknown option(s): " + ", ".join(sorted(extra)))
    limit = opts.get("limit", 12)
    import uv_cut_relocation as cut
    hair = c.plan.cut.hair
    paid, owner, ordered = _crown_chart_links(faces, labels, cap, limit)
    field = hair.field(vertices, faces, cap)
    ctx = dict(cut=cut, hair=hair, vertices=vertices, faces=faces, layout=layout,
               field=field, owner=owner, paid=paid)
    rows = []
    for (a, b), shared in ordered:
        row = _weld_pair_trial(ctx, a, b, shared)
        if row is not None:
            rows.append(row)
    return _anatomy_summary(rows)


def anatomy(path, limit=12):
    """Direction-guard anatomy of one atlas, independent of any pre-existing slit."""
    vertices, faces, layout, labels, cap = read(path)
    if len(cap) < 300:
        raise ValueError('no crown region')
    return weld_anatomy(vertices, faces, layout, labels, cap, limit=limit)


def _add_counts(target, source):
    """把一轮报告的计数字典累加进总账（None 视作空）。"""
    for name, value in (source or {}).items():
        target[name] = target.get(name, 0) + value


def _accumulate_tail(out, trials):
    """汇总一轮里的 tail_trials：通过数与被方向闸拦下的试焊解剖。"""
    if not trials:
        return
    blocked = [trial for trial in trials if trial.get('max_turn_deg') is not None
               and not trial.get('direction_pass')]
    out['tail']['trials'] = out['tail'].get('trials', 0) + len(trials)
    out['tail']['geometry_pass'] = out['tail'].get('geometry_pass', 0) + sum(
        1 for trial in trials if 'max_turn_deg' in trial)
    out['tail']['direction_pass'] = out['tail'].get('direction_pass', 0) + sum(
        bool(trial.get('direction_pass')) for trial in trials)
    out['tail']['blocked_reversed'] = out['tail'].get('blocked_reversed', 0) + sum(
        bool(trial.get('peak_reversed')) for trial in blocked)
    out['direction_anatomy'] = dict(
        median_turn_deg=round(float(np.median([trial['max_turn_deg'] for trial in blocked])), 2)
        if blocked else None,
        peak_face=[trial.get('peak_face') for trial in blocked],
        peak_before_deg=[round(trial['peak_before_deg'], 1) for trial in blocked
                         if trial.get('peak_before_deg') is not None],
        reversed_before=[trial.get('reversed_before') for trial in blocked])


def ledger(report):
    """Rescue chain counts from one --crown-relocate run, independent of model."""
    rows = report.get('history') or []
    out = dict(source=report.get('source'), charts=(report.get('after') or {}).get('charts'),
               rounds=len(rows), trials=0, accepted=0, rejected={}, safe_steps={},
               geometry_detail={}, tail={}, cone={}, direction_anatomy={})
    for key in ('seam_per_sqrt_area', 'uv_gap_per_sqrt_area', 'dist_p95', 'dist_p99',
                'overlap_pairs', 'degenerate_triangles'):
        out[key] = (report.get('after') or {}).get(key)
    for row in rows:
        out['trials'] += row.get('trials', 0)
        out['accepted'] += row.get('accepted', 0)
        for key in ('rejected', 'safe_steps', 'geometry_detail'):
            _add_counts(out[key], row.get(key))
        _accumulate_tail(out, row.get('tail_trials') or [])
        for test in (row.get('cone') or {}).get('tests', []):
            reason = test.get('reason', 'unset')
            out['cone'][reason] = out['cone'].get(reason, 0) + 1
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--obj', action='append', type=Path, default=[],
                        help='atlas OBJ to measure relocation preconditions (repeatable)')
    parser.add_argument('--report', action='append', type=Path, default=[],
                        help='uv_island_coarsen --crown-relocate report JSON (repeatable)')
    parser.add_argument('--anatomy', action='append', type=Path, default=[],
                        help='atlas OBJ to weld adjacent crown charts and audit the direction guard (repeatable)')
    parser.add_argument('--limit', type=int, default=12, help='chart pairs per --anatomy atlas')
    parser.add_argument('--json', type=Path, help='write the combined audit here')
    args = parser.parse_args(argv)
    if not args.obj and not args.report and not args.anatomy:
        parser.error('give at least one --obj, --anatomy or --report')
    if args.limit < 1:
        parser.error('--limit must be positive')
    for path in (*args.obj, *args.report, *args.anatomy):
        if not path.exists():
            parser.error(f'missing {path}')
    if args.json and args.json.exists():
        parser.error('use a new --json destination')
    result = dict(structure=[], ledger=[], anatomy=[])
    for path in args.obj:
        row = dict(name=path.name)
        try:
            row.update(atlas(path))
        except (ValueError, KeyError) as exc:
            row['reason'] = str(exc)
        result['structure'].append(row)
    for path in args.anatomy:
        row = dict(name=path.name)
        try:
            row.update(anatomy(path, args.limit))
        except (ValueError, KeyError) as exc:
            row['reason'] = str(exc)
        result['anatomy'].append(row)
    for path in args.report:
        result['ledger'].append(dict(name=path.name, **ledger(json.loads(path.read_text(encoding='utf8')))))
    for row in result['structure']:
        print(f"STRUCT {json.dumps(row, ensure_ascii=False)}")
    for row in result['ledger']:
        print(f"LEDGER {json.dumps(row, ensure_ascii=False)}")
    for row in result['anatomy']:
        print(f"ANATOMY {json.dumps({k: v for k, v in row.items() if k != 'rows'}, ensure_ascii=False)}")
    if args.json:
        write_json(args.json, result, indent=2)
    print('AUDIT OK')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
