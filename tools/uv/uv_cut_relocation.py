"""Independent seam ledger and joint ARAP probes. No atlas writes."""
import argparse
import json
import time
from dataclasses import dataclass
from pathlib import Path
from collections import Counter, defaultdict
from itertools import combinations

import numpy as np
if __package__:
    from . import uv_island_coarsen as c
else:
    import uv_island_coarsen as c

from tools.uv.uv_part_regions import classify_parts

m = c.panels.metrics


def yukina(lo, hi, point):
    """Yukina casual v2 only. +X front, Y up, metres. Approximate spatial bins."""
    x, y, z = point
    if hi[1] > .96 and lo[1] < .72:
        if y < .795:
            return 'upper_chest'
        if y < .826:
            return 'neck_zone'
        if abs(z) > .041 and .84 < y < .884 and x < .097:
            return 'ear_zone'
        return 'face_zone' if x > .084 and y < .91 else 'cranium'
    if lo[1] < .7 and hi[1] > .88 and hi[2] > .14:
        return 'side_lock'
    if lo[1] > .87 and hi[2] < .01 and lo[2] < -.04:
        return 'bow_zone'
    if lo[1] > .9 and lo[2] > .04:
        return 'pin_zone'
    if lo[1] > .83 and hi[1] < .9 and lo[0] > .115:
        return 'facial_detail'
    if lo[1] > .78 and hi[1] < .825:
        return 'collar_zone'
    if lo[1] > .83 and hi[1] < .9 and hi[0] < .08:
        return 'rear_head'
    return 'unresolved'


def save(path, data):
    from proc_io import write_json
    if path.exists():
        raise FileExistsError(str(path))
    write_json(path, data, indent=1)


def ledger(source, reference, out, png):
    from PIL import Image, ImageDraw
    v, f, ft, u = m.load_obj(source)
    p, g, gt, b = m.load_obj(reference)
    match, proof = m.matched_faces(v, f, p, g)
    if not np.allclose([v[:, 1].min(), v[:, 1].max()], [0, 1], atol=.001):
        raise ValueError('Yukina profile expects normalized Y')
    def audit(x, faces, uv, tex):
        mask = m.measure(x[:, [2, 1, 0]] * [-1000, 1000, 1000], faces, uv, tex,
                         return_masks=True)[-1]
        return mask, {tuple(sorted(pair)): k for k, pair in enumerate(m.build_edges(mask['F'])[1])
                      if len(pair) == 2}
    a, left = audit(v, f, u, ft)
    r, right = audit(p, g, b, gt)
    if not np.array_equal(a['F'],f):
        raise ValueError('source requires unique positions')
    adj = m.build_edges(f)[1]
    parts = classify_parts(v, f, adj)
    shell = np.asarray(c.panels.components(len(f), [pair for pair in adj if len(pair)==2])[0])
    bounds = {}
    for s in np.unique(shell[parts == 'other']):
        points = v[f[(shell == s) & (parts == 'other')]].reshape(-1, 3)
        bounds[int(s)] = [points.min(0).tolist(), points.max(0).tolist()]
    rows = defaultdict(lambda: dict.fromkeys(('local','reference','local_internal','reference_internal',
                                            'local_visible','reference_visible','both'), 0.))
    graph = []
    im = Image.new('RGB', (1800, 1260), '#101927')
    draw = ImageDraw.Draw(im)
    for side in range(2):
        draw.text((90+900*side, 25), ('LOCAL','TRIPO')[side]+'   /   OTHER   /   ALL DEPTHS', font_size=31)
        for tri in f[parts=='other']:
            draw.polygon([(470+side*900+z*2800, 100+(1-y)*2800) for x,y,z in v[tri]], fill='#34445c')
    count = 0
    for (i,j), k in left.items():
        h = right.get(tuple(sorted((match[i], match[j]))))
        if h is None:
            continue
        count += 1
        edge = a['E'][k]
        points = a['P'][edge]
        length = float(np.linalg.norm(points[0]-points[1]))
        region = parts[i] if parts[i] == parts[j] else 'interface'
        tags = ['total', region]
        gaps = [bool(a['uv_gap'][k]), bool(r['uv_gap'][h])]
        internal = [not a['seam'][k], not r['seam'][h]]
        visible = bool(a['vis'][i] and a['vis'][j])
        if region == 'other':
            xyz = points[:, [2,1,0]] * [.001,.001,-.001]
            zone = yukina(*bounds[shell[i]], xyz.mean(0))
            tags.append('other/'+zone)
            graph.append(dict(vertices=edge.tolist(), faces=[int(i),int(j)], shell=int(shell[i]), zone=zone,
                              mm=length, gap=gaps, internal=internal, visible=visible))
            for side, gap in enumerate(gaps):
                if gap:
                    draw.line([(470+900*side+z*2800,100+(1-y)*2800) for x,y,z in xyz],
                              fill='white' if all(gaps) else ('#ff9770','#4ce5ce')[side], width=4)
        for tag in tags:
            row = rows[tag]
            if all(gaps):
                row['both'] += length
            for side, name in enumerate(('local','reference')):
                if gaps[side]:
                    row[name] += length
                    if internal[side]:
                        row[name+'_internal'] += length
                    if visible:
                        row[name+'_visible'] += length
    for tag, row in rows.items():
        row['delta'] = row['local'] - row['reference']
        row['priority'] = ('high' if tag in ('other/face_zone','other/neck_zone','other/side_lock','cap')
                           else 'medium' if tag in ('other/ear_zone','skirt','other/upper_chest','other/cranium')
                           else 'unassigned')
    proof['common_edges'] = count
    save(out/'other_semantic.json', dict(profile='Yukina casual v2 spatial estimates, not anatomical labels',
         source=str(source), reference=str(reference), correspondence=proof, bounds=bounds,
         indexing='local welded vertices, source faces, zero based. Flags [local,ref]. internal means same chart.',
         edges=graph))
    save(out/'other_seam_breakdown.json', rows)
    draw.text((90,1190),'Orange: local only    /    White: shared    /    Teal: Tripo only    /    Includes hidden seams',font_size=29)
    im.save(png)
    print({k:round(row['delta'],2) for k,row in rows.items()})

def compact(keys):
    return np.unique(keys, return_inverse=True)[1].reshape(-1, 3)


def join(mesh, pairs):
    """All equalities enter one quotient before any relaxation."""
    parent = np.arange(mesh.max()+1)
    for x, y in pairs:
        parent[parent == parent[y]] = parent[x]
    return compact(parent[mesh])


def release(mesh, edge):
    """Remove one fan adjacency at each end. Preserve every unrelated UV fan."""
    result = mesh.copy()
    for x, y in (edge, edge[::-1]):
        faces = np.flatnonzero((mesh == x).any(1))
        groups = np.arange(len(faces))
        seen = {}
        for n, face in enumerate(faces):
            for vertex in mesh[face]:
                if vertex in (x, y):
                    continue
                j = seen.setdefault(vertex, n)
                groups[groups == groups[n]] = groups[j]
        if len(np.unique(groups)) == 2 and len(set(groups[n] for n,k in enumerate(faces) if y in mesh[k])) == 2:
            subset = faces[groups != groups[0]]
            ii, jj = np.where(mesh[subset] == x)
            result[subset[ii], jj] = result.max()+1
    return compact(result)


def network(faces, old, paid):
    keys = np.column_stack((faces.ravel(), old.reshape(-1, 2)))
    mesh = np.unique(keys, axis=0, return_inverse=True)[1].reshape(-1, 3)
    edges, corners = [], []
    for edge, pair in zip(*m.build_edges(faces)):
        if len(pair)==2 and tuple(sorted(edge)) in paid:
            edges.append(tuple(sorted(edge)))
            corners.append([[3*i+int(np.argmax(faces[i]==x)) for i in pair] for x in edge])
    return mesh, edges, np.asarray(corners, int).reshape(-1,2,2)


def split_edges(topology, corners):
    """Exact topological splits, distinct from the coordinate tolerance in gaps()."""
    ends = topology.ravel()[corners]
    return (ends[:, :, 0] != ends[:, :, 1]).any(1)


def crease_exchange(v, faces, old, paid, patch, report):
    '''Close two paid edges together and release one connected shorter fold path.'''
    from itertools import combinations
    base, edges, corners = network(faces, old, paid)
    if not edges:
        report.update(old_edges=0,pairs=0,attempts=0,exact=0)
        return []
    initial = split_edges(base, corners)
    before = gaps(old,corners)
    a,b,c = v[faces].transpose(1,0,2)
    normal = np.cross(b-a,c-a)
    normal /= np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1e-30)
    x,y = normal[corners[:,0]//3].transpose(1,0,2)
    angle = np.degrees(np.arccos(np.clip((x*y).sum(1),-1,1)))
    lengths = np.linalg.norm(np.diff(v[edges],axis=1)[:,0],axis=1)
    near = np.isin(edges,faces[patch]).any(1)
    report.update(old_edges=int(before.sum()),pairs=0,attempts=0,exact=0)
    options = {}
    for pair in combinations(np.flatnonzero(initial & before),2):
        if not near[list(pair)].any():
            continue
        report['pairs'] += 1
        top = join(base,base.ravel()[corners[list(pair)]].reshape(-1,2))
        expected = initial.copy()
        expected[list(pair)] = False
        if not np.array_equal(split_edges(top, corners),expected):
            continue
        credit = lengths[list(pair)].sum()
        allowed = np.flatnonzero(~initial & (angle>40) & (lengths<credit))
        stack = [(top,(),None,credit)]
        while stack:
            current,path,end,balance = stack.pop()
            for j in allowed:
                if j in path or lengths[j]>=balance or (end is None and not near[j]):
                    continue
                u,w = edges[j]
                if end is not None and end not in (u,w):
                    continue
                report['attempts'] += 1
                trial = release(current,current.ravel()[corners[j,:,0]])
                chain = path+(int(j),)
                check = expected.copy()
                check[list(chain)] = True
                if not np.array_equal(split_edges(trial, corners),check):
                    continue
                net = float(balance-lengths[j])
                info = dict(close=np.asarray(edges)[list(pair)].tolist(),
                            open=np.asarray(edges)[list(chain)].tolist(),
                            folds=angle[list(chain)].tolist(),net_mm=1000*net)
                options[trial.tobytes()] = (net,trial,info)
                if len(chain)<3:
                    for nxt in (u,w):
                        if nxt!=end:
                            stack.append((trial,chain,nxt,net))
    report['exact'] = len(options)
    return sorted(options.values(),key=lambda item:-item[0])


def weld_turn_floor(old, corners):
    """Minimum worst turn for exact welding, with both copies in the same 3D order."""
    ends = old.reshape(-1,2)[corners]
    vectors = ends[:,1]-ends[:,0]
    z = vectors[...,0]+1j*vectors[...,1]
    return .5*np.abs(np.angle(z[:,0]*z[:,1].conj(),deg=True))


def gaps(trial, corners):
    ends = trial.reshape(-1,2)[corners]
    return np.max(abs(ends[:,:,0]-ends[:,:,1]), axis=(1,2)) > 1e-4


def proposals(faces, old, edges, corners, mesh, lengths, budget, release_mask=None):
    paths = list(c.slit_candidates(faces, old, paths_only=True))
    before = gaps(old, corners)
    options = []
    for path in paths:
        choices = []
        for n in sorted(set([1,2,len(path)//4,len(path)//2,len(path)*3//4,len(path)])):
            if 0 < n <= len(path):
                top = join(mesh, path[:n])
                closed = before & ~split_edges(top, corners)
                if closed.any():
                    choices.append((path[:n], closed))
        options.append(choices)
    batches = defaultdict(list)
    for i,j in combinations(range(len(paths)),2):
        if set(paths[i]) & set(paths[j]):
            continue
        for p, a in options[i]:
            for q, b in options[j]:
                if not (a & b).any():
                    batches['joint'].append((float(lengths[a|b].sum()), p+q, None))
    for choices in options:
        for p, closed in choices:
            top = join(mesh,p)
            # A release must meet the remaining slit boundary near the closed prefix.
            end = top.ravel()[corners]
            opened = split_edges(top, corners)
            boundary = np.unique(end[opened])
            near = np.unique(top[np.isin(top, end[closed]).any(1)])
            for k in np.flatnonzero(~opened & ~before & np.isin(end[:,:,0],np.intersect1d(near,boundary)).any(1)):
                if release_mask is not None and not release_mask[k]:
                    continue
                gain = float(lengths[closed].sum()-lengths[k])
                if gain > 0:
                    batches['move'].append((gain,p,int(k)))
    for kind, batch in batches.items():
        ranked = sorted(batch,key=lambda x:-x[0])
        seen = set()
        # Interleave long and short cuts under a fixed solve budget.
        for item in zip(ranked, reversed(ranked)):
            for gain, pairs, k in item:
                top = join(mesh,pairs)
                if k is not None:
                    top = release(top,top.ravel()[corners[k,:,0]])
                    if not split_edges(top, corners)[k]:
                        continue
                key = top.tobytes()
                if key in seen:
                    continue
                seen.add(key)
                yield kind, top, np.flatnonzero(before & ~split_edges(top, corners)), k
                if len(seen)>=budget:
                    break
            if len(seen)>=budget:
                break


@dataclass(frozen=True)
class CutPathContext:
    """Shared relocation geometry for crease/release path search."""
    faces: object
    old: object
    mesh: object
    corners: object
    lengths: object
    crease: object


def crease_paths(ctx, depth, budget, *, min_depth=2, screen=None):
    """Close a slit prefix and open a simple crease chain before a single solve."""
    faces, old, mesh, corners, lengths, crease = (
        ctx.faces, ctx.old, ctx.mesh, ctx.corners, ctx.lengths, ctx.crease)
    before = gaps(old, corners)
    initial = split_edges(mesh, corners)
    options = {}
    for path in c.slit_candidates(faces, old, paths_only=True):
        for n in sorted({len(path), len(path)*3//4, len(path)//2, 2, 3, min_depth}, reverse=True):
            if n > len(path) or n < min_depth:
                continue
            base = join(mesh, path[:n])
            base_open = split_edges(base, corners)
            closed = before & ~base_open
            if screen is not None and not screen(closed):
                continue
            credit = lengths[closed].sum()
            if credit <= 0:
                continue
            ends = base.ravel()[corners[:, :, 0]]
            links = defaultdict(list)
            for k in np.flatnonzero(crease & ~initial & (lengths < credit)):
                x, y = ends[k]
                links[x].append((k, y))
                links[y].append((k, x))
            # A new slit must originate on a boundary of the joined chart.
            sides = np.sort(np.stack((base, np.roll(base, 1, axis=1)), axis=2).reshape(-1,2),axis=1)
            unique, counts = np.unique(sides, axis=0, return_counts=True)
            near = np.unique(base[np.isin(base, ends[closed]).any(1)])
            starts = np.intersect1d(near, unique[counts == 1])
            stack = [(x, (x,), (), credit, base) for x in starts]
            while stack:
                x, seen, chain, gain, top = stack.pop()
                for k, y in links[x]:
                    if y in seen or lengths[k] >= gain:
                        continue
                    candidate = release(top, top.ravel()[corners[k,:,0]])
                    opened = chain + (int(k),)
                    expected = base_open.copy()
                    expected[list(opened)] = True
                    if not np.array_equal(split_edges(candidate, corners), expected):
                        continue
                    net = float(gain-lengths[k])
                    if len(opened) >= min_depth:
                        options[candidate.tobytes()] = (net, candidate, len(opened))
                    if len(opened) < depth:
                        stack.append((y, seen+(y,), opened, net, candidate))
    ranked = sorted(options.values(), key=lambda item: -item[0])
    if screen is not None and len(ranked)>budget and budget>=2:
        # Also retain short moves, as high-gain prefixes may be infeasible.
        ranked = ranked[:budget-budget//2]+ranked[-(budget//2):]
    yield from ranked[:budget]


def joint_release(ctx, release_mask, *, budget=16, min_depth=3, max_depth=8,
                  pairs=2, screen=None):
    """Close one or two slit groups and release a connected 3D fold chain."""
    faces, old, mesh, corners, lengths, crease = (
        ctx.faces, ctx.old, ctx.mesh, ctx.corners, ctx.lengths, ctx.crease)
    before = gaps(old, corners)
    initial = split_edges(mesh, corners)
    paths = list(c.slit_candidates(faces, old, paths_only=True))
    prefix = {}
    for i, path in enumerate(paths):
        choices = []
        for n in sorted({len(path), len(path)*3//4, len(path)//2, 3, 2}, reverse=True):
            if not min_depth <= n <= len(path):
                continue
            top = join(mesh, path[:n])
            opened = split_edges(top, corners)
            closed = before & ~opened
            if closed.any() and (screen is None or screen(closed)):
                choices.append((path[:n], closed))
        prefix[i] = choices
    batches = []
    for i, choices in prefix.items():
        for pair, closed in choices:
            batches.append((pair, closed, 1))
    if pairs > 1:
        for i, j in combinations(prefix, 2):
            if set(paths[i]) & set(paths[j]):
                continue
            for p, a in prefix[i]:
                for q, b in prefix[j]:
                    if not (a & b).any():
                        batches.append((p+q, a | b, 2))
    options = {}
    for pairs_uv, closed, groups in batches:
        base = join(mesh, pairs_uv)
        base_open = split_edges(base, corners)
        if not np.array_equal(closed, before & ~base_open):
            continue
        credit = float(lengths[closed].sum())
        if credit <= 0:
            continue
        ends = base.ravel()[corners[:, :, 0]]
        links = defaultdict(list)
        allowed = release_mask & crease & ~initial & (lengths < credit)
        for k in np.flatnonzero(allowed):
            x, y = ends[k]
            links[int(x)].append((k, int(y)))
            links[int(y)].append((k, int(x)))
        sides = np.sort(np.stack((base, np.roll(base, 1, axis=1)), axis=2).reshape(-1, 2), axis=1)
        unique, counts = np.unique(sides, axis=0, return_counts=True)
        boundary = set(unique[counts == 1].ravel().tolist())
        near = set(base[np.isin(base, ends[closed]).any(1)].ravel().tolist())
        for start in sorted(near & boundary):
            stack = [(start, (start,), (), credit, base)]
            while stack:
                x, seen, chain, gain, top = stack.pop()
                for k, y in links[x]:
                    if y in seen or lengths[k] >= gain:
                        continue
                    candidate = release(top, top.ravel()[corners[k, :, 0]])
                    opened = chain + (int(k),)
                    expected = base_open.copy()
                    expected[list(opened)] = True
                    if not np.array_equal(split_edges(candidate, corners), expected):
                        continue
                    net = float(gain-lengths[k])
                    if len(opened) >= min_depth:
                        options[candidate.tobytes()] = (net, candidate, len(opened), closed, groups)
                    if len(opened) < max_depth:
                        stack.append((y, seen+(y,), opened, net, candidate))
    ranked = sorted(options.values(), key=lambda item: -item[0])
    if len(ranked) > budget and budget >= 2:
        ranked = ranked[:budget-budget//2] + ranked[-(budget//2):]
    yield from ranked[:budget]


def pareto(rows):
    keys = ('gap_mm','visible_mm','p95','p99','turn_deg')
    def dominates(a,b):
        return all(a[k]<=b[k] for k in keys) and any(a[k]<b[k] for k in keys)
    return [i for i,a in enumerate(rows) if not any(dominates(b,a) for b in rows)]


def experiment(source, ledger_path, output, budget, direction_weight=0.):
    data = json.loads(ledger_path.read_text(encoding='utf8'))
    if Path(data['source']).resolve()!=source.resolve():
        raise ValueError('wrong ledger')
    v,f,ft,u = m.load_obj(source)
    roots = np.array(m.up.uv_topo_face_labels((f+1).tolist(),(ft+1).tolist(),u.tolist(),len(v))[0])
    edges, adj = m.build_edges(f)
    paid = {tuple(sorted(e)) for e,p in zip(edges,adj) if len(p)==2}
    visible = {tuple(sorted(e['vertices'])):e['visible'] for e in data['edges']}
    target = {e['shell'] for e in data['edges'] if e['zone']=='face_zone'}
    shells = np.asarray(c.panels.components(len(f),[p for p in adj if len(p)==2])[0])
    allowed = np.isin(shells,list(target)) & (c.panels.adjacency(v,f)[0]=='other')
    for group in c.plan.discover(v,f).values():
        allowed[group] = False
    weights = m.face_areas3(v,f)
    report = dict(source=str(source), direction_weight=direction_weight,budget_per_mode_per_chart=budget, charts=[])
    for label in np.unique(roots[allowed]):
        ids = np.flatnonzero(roots==label)
        old = u[ft[ids]]
        w = weights[ids]
        if (not allowed[ids].all() or len(ids)<3 or w.min()<=0
                or np.linalg.det(old[:,1:]-old[:,:1]).min()<=1e-14):
            continue
        faces = f[ids]
        mesh, links, corners = network(faces,old,paid)
        if not links or not gaps(old,corners).any():
            continue
        lengths = np.linalg.norm(v[np.asarray(links)[:,0]]-v[np.asarray(links)[:,1]],axis=1)*1000
        vis = np.array([visible.get(e,False) for e in links])
        common = np.array([e in visible for e in links])
        def metrics(q):
            gap = gaps(q,corners)
            ratio = w/np.linalg.det(q[:,1:]-q[:,:1])
            ratio /= np.median(ratio)
            p95,p99 = np.percentile(np.maximum(ratio,1/ratio),[95,99])
            def angle(x):
                d = np.roll(x,-1,axis=1)-x
                return d[...,0]+1j*d[...,1]
            turn = np.degrees(abs(np.angle(angle(q)/angle(old)))).max()
            return dict(gap_mm=float(lengths[gap].sum()),common_mm=float(lengths[gap&common].sum()),
                        visible_mm=float(lengths[gap&vis].sum()),p95=float(p95),p99=float(p99),turn_deg=float(turn))
        row = dict(first_face=int(ids[0]), faces=len(ids), baseline=metrics(old), accepted=[], diagnostics=[], rejects=defaultdict(Counter))
        report['charts'].append(row)
        clock = time.perf_counter()
        base = old.copy()
        # Run the unmodified greedy solver on this chart with global paid edges.
        greedy = c.multi_arap(v,faces,base,roots[ids],w,edges,adj,{},
                              limit=2., delta=.05, steps=4)
        row['greedy'] = dict(trials=greedy['trials'],rejected=dict(greedy['rejected']),
                             accepted=greedy['accepted'],seconds=time.perf_counter()-clock,**metrics(base))
        clock = time.perf_counter()
        floor = weld_turn_floor(old,corners)
        row['turn_bounds'] = []
        for kind, top, closed, opened in proposals(faces,old,links,corners,mesh,lengths,budget):
            reject = row['rejects'][kind]
            if len(closed) and floor[closed].max() > 5.+1e-9:
                k = closed[np.argmax(floor[closed])]
                row['turn_bounds'].append(dict(kind=kind, edge=list(map(int,links[k])),
                                               mm=float(lengths[k]), minimum_deg=float(floor[k])))
                reject['direction_bound'] += 1
                continue
            q = c.local_weld(top, old, rings=16, arap=True, direction_weight=direction_weight)
            if not c.panels.acceptable(w,q,2.):
                reject['geometry']+=1
                continue
            if not c.stretch_ok(w,old,q,roots[ids],.05):
                reject['stretch']+=1
                continue
            # Record the same global rotation even for rejected trials, without changing the gate.
            def unit(x):
                d = np.roll(x,-1,axis=1)-x
                z = d[...,0]+1j*d[...,1]
                return z/np.maximum(abs(z),1e-30)
            theta = np.angle(np.sum(unit(old)*np.conj(unit(q))*w[:,None]))
            co,si = np.cos(theta),np.sin(theta)
            aligned = q @ np.array([[co,si],[-si,co]])
            row['diagnostics'].append(dict(kind=kind,closed_edges=len(closed),release=opened,
                **metrics(aligned*np.sqrt(c.area(old)/c.area(aligned)))))
            q = c.sleeve_fit(old,q,w)
            if q is None:
                reject['direction']+=1
                continue
            if not c.winding_ok(v,faces,q):
                reject['winding']+=1
                continue
            q = (q-q.mean((0,1)))*np.sqrt(c.area(old)/c.area(q))+old.mean((0,1))
            gap = gaps(q,corners)
            if gap[closed].any() or (opened is not None and not gap[opened]):
                reject['unrealized']+=1
                continue
            row['accepted'].append(dict(kind=kind,close=[list(map(int,links[k])) for k in closed],
                open=None if opened is None else list(map(int,links[opened])), **metrics(q)))
        row['seconds'] = time.perf_counter()-clock
        row['pareto'] = pareto(row['accepted'])
        print(ids[0],row['rejects'],len(row['accepted']),flush=True)
    save(output, report)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=Path)
    parser.add_argument('directory',type=Path)
    parser.add_argument('--reference',type=Path)
    parser.add_argument('--png',type=Path)
    parser.add_argument('--budget',type=int,default=12)
    parser.add_argument('--direction-weight',type=float,default=0.)
    args = parser.parse_args()
    if not np.isfinite(args.direction_weight) or args.direction_weight < 0:
        parser.error('invalid direction weight')
    if args.budget < 1:
        parser.error('budget must be positive')
    if args.reference:
        if not args.png or args.png.exists():
            parser.error('provide a new --png destination')
        args.directory.mkdir(exist_ok=True,parents=True)
        ledger(args.source,args.reference,args.directory,args.png)
    else:
        name = f'directed_{args.direction_weight:g}.json' if args.direction_weight else 'joint.json'
        experiment(args.source,args.directory/'other_semantic.json',args.directory/name,args.budget,args.direction_weight)

