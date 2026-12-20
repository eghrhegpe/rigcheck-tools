# -*- coding: utf-8 -*-
"""uv_island_base.py — 相邻岛合并的几何、切缝与服装方向分析原语。"""
from itertools import combinations, chain
from collections import defaultdict
import numpy as np

from tools.uv import uv_island_retry as retry
from tools.uv import uv_chart_merge
from tools.uv.uv_part_regions import detail_regions
from tools.uv.uv_facade_attr import facade_attr as patched_attr

panels = retry.panels
plan = retry.plan


def skirt_bridges(rows):
    """Grow partial welds from high-priority edges without crossing disconnected hems."""
    yield set(chain.from_iterable(edge for _, edge in rows))
    for _, seed in rows[:4]:
        zone = set(seed)
        stages = [zone.copy()]
        for _ in range(4):
            wider = zone.union(*(edge for _, edge in rows if zone.intersection(edge)))
            if wider == zone:
                break
            stages.append(wider)
            zone = wider
        yield from reversed(stages)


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


def recuts(v, faces, layout, bridges, weld=False):
    """Reconnect face corners around the interface, retaining a connected dual tree."""
    edges, adjacent = panels.metrics.build_edges(faces)
    rows = []
    old = 0.
    for edge, pair in zip(edges, adjacent):
        if len(pair) != 2:
            continue
        i, j = pair
        corners = [(3*i + list(faces[i]).index(x), 3*j + list(faces[j]).index(x)) for x in edge]
        length = np.linalg.norm(v[edge[0]] - v[edge[1]])
        cut = any(not np.array_equal(layout.reshape(-1, 2)[a], layout.reshape(-1, 2)[b])
                  for a, b in corners)
        old += length * cut
        rows.append((length, i, j, corners, set(edge), cut))
    rows.sort(key=lambda row: -row[0])
    def root(parent, x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for bridge in bridges:
        zone = set(bridge)
        for mode in (('weld', 'swap', 'open') if weld else ('swap', 'open')):
            dual = list(range(len(faces)))
            parent = list(range(faces.size))
            for length, i, j, corners, edge, cut in rows:
                local = edge <= zone if mode == 'weld' else not zone.isdisjoint(edge)
                if cut and not local:
                    continue
                a, b = root(dual, i), root(dual, j)
                if mode != 'weld' and a == b and local and (mode == 'open' or cut and edge != zone):
                    continue
                dual[a] = b
                for x, y in corners:
                    parent[root(parent, x)] = root(parent, y)
            if len({root(dual, i) for i in range(len(dual))}) != 1:
                continue
            roots = [root(parent, i) for i in range(len(parent))]
            cost = sum(row[0] for row in rows if any(roots[x] != roots[y] for x, y in row[3]))
            if cost < old - 1e-10:
                _, first, inverse = np.unique(roots, return_index=True, return_inverse=True)
                yield faces.ravel()[first], inverse.reshape(-1, 3)


def groups(options, size, blocked, members=None):
    graph = defaultdict(dict)
    for (a, b), rows in options.items():
        graph[a][b] = graph[b][a] = sum(s for s, _ in rows)
    scores = {}
    for seed in graph:
        frontier = {(seed,)}
        for _ in range(size - 1):
            choices = {tuple(sorted((*g, x))) for g in frontier for y in g
                       for x in graph[y] if x not in g}
            ranked = {g: sum(graph[a].get(b, 0) for a, b in combinations(g, 2))
                      for g in choices if g not in blocked}
            frontier = sorted(ranked, key=lambda g: (-ranked[g], g))[:6]
        scores.update({g: ranked[g] for g in frontier})
    taken = set()
    def priority(g):
        faces = sum(len(members[k]) for k in g) if members is not None else 0
        return faces, -scores[g], g
    for g in sorted(scores, key=priority):
        if taken.isdisjoint(g):
            taken.update(g)
            yield g


def sleeve_fit(old, trial, weights):
    """Fit a single rotation and retain the original sleeve edge directions."""
    def unit(t):
        d = np.roll(t, -1, axis=1) - t
        z = d[..., 0] + 1j*d[..., 1]
        return z / np.maximum(abs(z), 1e-30)
    turn = unit(old) * np.conj(unit(trial))
    angle = np.angle(np.sum(turn * weights[:, None]))
    if np.max(abs(np.angle(turn * np.exp(-1j*angle)))) > np.deg2rad(5):
        return None
    c, s = np.cos(angle), np.sin(angle)
    return trial @ np.array([[c, s], [-s, c]])


def direction_fit(v, f, ids, trial, growth):
    local = {k: growth[i] for k, i in enumerate(ids)}
    return plan.cut.align(v, f[ids], trial, np.zeros(len(ids), int), local)


def edge_fit(faces, layout, split, edge):
    """Join one boundary edge by a direct similarity without re-unwrapping."""
    spans = (faces[:split], faces[split:])
    sides = (layout[:split], layout[split:])
    ends = []
    for mesh, uv in zip(spans, sides):
        rows = np.flatnonzero(np.isin(mesh, edge).sum(axis=1) == 2)
        if len(rows) != 1:
            return None
        i = rows[0]
        ends.append(np.array([uv[i, list(mesh[i]).index(k)] for k in edge]))
    dst, src = ends
    fit = uv_chart_merge.similarity_from_pairs(src, dst)
    if fit is None or not .8 <= fit['scale'] <= 1.25:
        return None
    result = layout.copy()
    result[split:] = sides[1] @ fit['R'].T * fit['scale'] + fit['t']
    for vertex, start, end in zip(edge, src, dst):
        mask = (spans[1] == vertex) & np.all(sides[1] == start, axis=2)
        result[split:][mask] = end
    return result


def region_links(labels, links, regions):
    owner = np.full(len(labels), -1)
    for k, ids in enumerate(regions.values()):
        owner[ids] = k
    for label in np.unique(labels[owner >= 0]):
        mask = labels == label
        if len(np.unique(owner[mask])) > 1:
            owner[mask] = -1
    return [(a, b, s) for a, b, s in links if labels[a] != labels[b]
            and owner[a] >= 0 and owner[a] == owner[b]], owner


def pair_details(v, f, layout, labels, edges, adjacent, regions, limit, min_dot=0.):
    """Match disjoint charts per nonmanifold edge. Only UV corners and labels change."""
    region = np.full(len(f), -1)
    for k, ids in enumerate(regions.values()):
        region[ids] = k
    for label in np.unique(labels[region >= 0]):
        mask = labels == label
        if np.unique(region[mask]).size > 1:
            region[mask] = -1
    normals = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
    weights = np.linalg.norm(normals, axis=1)
    normals /= np.maximum(weights[:, None], 1e-18)

    def score(rows):
        return len(rows), sum(row[0] for row in rows)

    def matching(faces, edge):
        if len(faces) < 2:
            return []
        i, *tail = faces
        best = matching(tail, edge)

        def forward(index):
            return f[index, (list(f[index]).index(edge[0]) + 1) % 3] == edge[1]

        for j in tail:
            if region[i] < 0 or region[i] != region[j] or labels[i] == labels[j]:
                continue
            dot = float(normals[i] @ normals[j])
            if dot < min_dot or forward(i) == forward(j):
                continue
            left, right = sorted([np.flatnonzero(labels == labels[k]) for k in (i, j)],
                                 key=len, reverse=True)
            ids = np.r_[left, right]
            trial = edge_fit(f[ids], layout[ids], len(left), edge)
            if trial is None or not panels.acceptable(weights[ids], trial, limit):
                continue
            if not winding_ok(v, f[ids], trial):
                continue
            rest = [k for k in tail if labels[k] not in (labels[i], labels[j])]
            option = [(dot, i, j, ids, trial)] + matching(rest, edge)
            if score(option) > score(best):
                best = option
        return best

    # Bound the exponential matching search on high-valence input.
    candidates = [(edge, faces) for edge, faces in zip(edges, adjacent)
                  if 3 <= len(faces) <= 6 and (region[faces] >= 0).any()]
    counts = defaultdict(int)
    for edge, faces in sorted(candidates, key=lambda x: -np.linalg.norm(v[x[0][0]] - v[x[0][1]])):
        for _, i, j, ids, trial in matching(faces, edge):
            layout[ids] = trial
            labels[ids] = labels[ids[0]]
            counts[list(regions)[region[i]]] += 1
    return dict(counts)


def slit_candidates(faces, layout, paths_only=False):
    """Close successive edges from a slit tip without welding unrelated UV fans."""
    keys = np.column_stack((faces.ravel(), layout.reshape(-1, 2)))
    unique, inverse = np.unique(keys, axis=0, return_inverse=True)
    mesh = inverse.reshape(-1, 3)
    ends = defaultdict(list)
    for edge, fs in zip(*panels.metrics.build_edges(faces)):
        if len(fs) != 2:
            continue
        pairs = [tuple(sorted(int(mesh[i, np.argmax(faces[i] == x)]) for i in fs)) for x in edge]
        a, b = pairs
        if all(x == y for x, y in pairs):
            continue
        ends[a].append(b)
        ends[b].append(a)
    paths = []
    for start in ends:
        if start[0] != start[1]:
            continue
        for node in ends[start]:
            path = []
            prev = start
            while node[0] != node[1] and node not in path:
                path.append(node)
                following = [p for p in ends[node] if p != prev]
                if len(following) != 1:
                    break
                prev, node = node, following[0]
            if path:
                paths.append(path)
    if paths_only:
        yield from paths
        return
    seen = set()
    for size in (None, 16, 8, 4, 2, 1):
        for path in paths:
            subset = tuple(sorted(path[:size]))
            if subset in seen:
                continue
            seen.add(subset)
            remap = np.arange(len(unique))
            for x, y in subset:
                remap[y] = x
            used, index = np.unique(remap[mesh], return_inverse=True)
            yield unique[used, 0].astype(int), index.reshape(-1, 3), len(subset)


def nearest_rotation(jac):
    """Closest proper 2D rotation per triangle, with identity for ties."""
    a, b, c, d = jac.reshape(-1, 4).T
    angle = np.arctan2(c-b, a+d)
    co, si = np.cos(angle), np.sin(angle)
    return np.stack((co, -si, si, co), axis=1).reshape(jac.shape)


def direction_cones(ref, degrees=4.5, guard=None):
    """Two half-planes per edge in rest coordinates, applied to the local Jacobian."""
    edge = np.roll(ref,-1,axis=1)-ref
    tangent = edge / np.linalg.norm(edge,axis=2,keepdims=True)
    if guard is not None:
        tangent = guard
    normal = tangent[...,::-1]*[-1.,1.]
    slope = np.tan(np.deg2rad(degrees))
    planes = np.stack((normal-slope*tangent,-normal-slope*tangent),axis=2)
    return (tangent[:,:,None,:,None]*planes[:,:,:,None,:]).reshape(-1,6,4)


def cone_penalty(jac, cones):
    """Squared distance penalty and half-gradient, as used by local_weld."""
    residual = np.maximum((cones @ jac.reshape(-1,4,1)),0.)
    return float(np.sum(residual**2)), (cones.transpose(0,2,1) @ residual).reshape(jac.shape)


def path_initial(v, faces, mesh, old, mode):
    """Seed the new topology only. ARAP still measures against the original UV."""
    count = np.bincount(mesh.ravel())
    def average(tri):
        result = np.zeros((len(count), 2))
        np.add.at(result, mesh, tri)
        return result / count[:, None]
    if mode == 'rigid':
        # Alternate per-face proper rigid fits and shared-corner consensus.
        pos = average(old)
        centered = old - old.mean(1, keepdims=True)
        for _ in range(6):
            target = pos[mesh]
            rot = nearest_rotation(centered.transpose(0, 2, 1) @ target)
            pos = average(centered @ rot + target.mean(1, keepdims=True))
        return pos
    from tools.uv import uv_disk_param as disk
    vertices = np.empty(len(count), int)
    vertices[mesh] = faces
    result = disk.slim_optimize(v[vertices], mesh.tolist(), range(len(mesh)),
                                maxiter=80 if mode == 'slim' else 0)
    ids = np.asarray(result['mesh']['face_cvs'])
    if len(np.unique(ids)) != len(count):
        raise ValueError('changed fan topology')
    remap = np.empty(len(count), int)
    remap[mesh] = ids
    if not np.array_equal(remap[mesh], ids):
        raise ValueError('split fan')
    pos = result['pos'][remap]
    pos -= pos.mean(0)
    if np.linalg.det(pos[mesh[:, 1:]]-pos[mesh[:, :1]]).sum() < 0:
        pos[:, 1] *= -1
    if not np.isfinite(pos).all() or np.any(np.linalg.det(pos[mesh[:, 1:]]-pos[mesh[:, :1]]) <= 0):
        raise ValueError('invalid seed orientation')
    rot = nearest_rotation((pos[mesh].reshape(-1, 2).T @ (old-old.mean((0, 1))).reshape(-1, 2))[None])[0]
    return (pos @ rot)*np.sqrt(area(old)/area(pos[mesh])) + old.mean((0, 1))


def untangle_seed(mesh, old, trial):
    """Seek a nearby positive seed. Only safe_relax must stay positive along its path."""
    start = np.zeros((mesh.max()+1, 2))
    start[mesh] = trial
    from scipy.optimize import minimize
    base = np.linalg.det(old[:, 1:]-old[:, :1])
    scale = np.sqrt(np.median(base))
    def untangle(x):
        a, b, c = (start[mesh]/scale+x.reshape(-1, 2)[mesh]).transpose(1, 0, 2)
        u, w = b-a, c-a
        gap = np.minimum(u[:,0]*w[:,1]-u[:,1]*w[:,0]-.25*base/scale**2, 0)
        du = gap[:,None]*w[:,::-1]*[1.,-1.]
        dw = gap[:,None]*u[:,::-1]*[-1.,1.]
        g = np.zeros_like(start)
        np.add.at(g, mesh, np.stack((-du-dw, du, dw), axis=1))
        return .5*(gap @ gap + .001*(x @ x)), g.ravel()+.001*x
    shift = minimize(untangle, np.zeros(start.size), jac=True, method='L-BFGS-B').x
    start += scale*shift.reshape(-1, 2)
    return start


def positive_step(edges, delta, floor=0.):
    """Limit motion before the first zero of any triangle, including double roots."""
    def cross(u, v):
        return u[:, 0]*v[:, 1]-u[:, 1]*v[:, 0]
    a, b = edges[:, 0], edges[:, 1]
    u, w = delta[:, 0], delta[:, 1]
    c = cross(a, b)-floor
    if not np.all(c > 0):
        raise ValueError('invalid start orientation')
    # Reciprocal roots of c + linear*t + quadratic*t**2.
    linear = cross(a, w)+cross(u, b)
    disc = linear**2-4*c*cross(u, w)
    inv = np.where(disc >= 0, (np.sqrt(np.maximum(disc, 0))-linear)/(2*c), 0.)
    return .9/max(.9, float(inv.max()))


def cone_step(slack, change):
    """Interior fraction before the first linear tangent constraint becomes tight."""
    if not np.all(slack > 0):
        raise ValueError('outside direction cone')
    shrinking = change < 0
    return min(1., .95*np.min(slack[shrinking]/-change[shrinking], initial=np.inf))


def safe_relax(energy, edges_at, x, margin=None):
    """Preconditioned L-BFGS with orientation-limited Armijo search."""
    history = []
    cost, g = energy(x)
    if not np.isfinite(cost):
        raise ValueError('invalid start orientation or energy')
    for _ in range(400):
        q = g.copy()
        alpha = []
        for s, y, rho in reversed(history):
            alpha.append(rho*(s @ q))
            q -= alpha[-1]*y
        if history:
            s, y, rho = history[-1]
            q *= (s @ y)/(y @ y)
        for s, y, rho in history:
            q += (alpha.pop()-rho*(y @ q))*s
        slope = g @ q
        if slope < 1e-16:
            break
        edges = edges_at(x)
        delta = edges_at(x-q)-edges
        step = positive_step(edges, delta)
        if margin is not None:
            step = min(step, cone_step(margin(edges), margin(delta)))
        for _ in range(30):
            z = x-step*q
            value, grad = energy(z)
            if value <= cost-1e-4*step*slope:
                break
            step *= .5
        else:
            break
        s, y = z-x, grad-g
        if s @ y > 1e-15:
            history = history[-5:]+[(s, y, 1./(s @ y))]
        x, g = z, grad
        if cost-value <= 1e-10*max(1., cost):
            break
        cost = value
    return x


def tail_penalty(log_ratio, limits):
    """Squared log-area hinges, exempting outliers above each percentile's upper rank.

    Ratios use the fixed rest median during descent. The final gate recomputes
    the actual median and linearly interpolated percentiles.
    """
    order = np.argsort(np.abs(log_ratio))
    half_grad = np.zeros_like(log_ratio)
    cost = 0.
    for q, bound in zip((.95, .99), limits):
        ids = order[:int(np.ceil((len(order)-1)*q))+1]
        z = log_ratio[ids]
        radius = max(0., np.log(bound)-.065)
        excess = z-np.clip(z, -radius, radius)
        cost += excess @ excess
        half_grad[ids] += excess
    return cost, half_grad


def chart_percentiles(weights, uv):
    r = weights/np.abs(np.linalg.det(uv[:,1:]-uv[:,:1]))
    r /= np.median(r)
    return np.percentile(np.maximum(r, 1/r), [95, 99])


def sigma_penalty(jac, floor):
    '''Squared singular-value deficits and half-gradient in rest UV coordinates.'''
    u,s,vh = np.linalg.svd(jac)
    d = np.minimum(s-floor,0.)
    return float(np.sum(d*d)), (u*d[:,None,:])@vh


def garment_axes(v, f, parts, uv):
    '''T-pose (+X front). Transport world tangents through each rest UV triangle.
    Uncertain projections and unclassified faces retain all three edge guards.
    '''
    def unit(x):
        return x/np.maximum(np.linalg.norm(x,axis=-1,keepdims=True),1e-20)
    out = unit(np.roll(uv,-1,axis=1)-uv)
    center = v[f].mean(1)
    mid = (v[:,2].min()+v[:,2].max())/2
    for name in ('sleeve','skirt','lower_body','footwear'):
        for side in (-1,1):
            ids = np.flatnonzero((parts==name)&(np.where(center[:,2]<mid,-1,1)==side))
            if not len(ids):
                continue
            tri = v[f[ids]]
            e = tri[:,1:]-tri[:,:1]
            n = unit(np.cross(e[:,0],e[:,1]))
            c = center[ids]
            axis = np.tile([0.,-1.,0.],(len(ids),1))
            if name=='sleeve':
                axis[:] = [0.,0.,side]
            elif name=='lower_body' and np.ptp(c[:,1])>1e-8:
                # Smooth slice centres, sampled on both sides of each height.
                h = max(np.ptp(c[:,1])*.055,1e-8)
                grid = np.linspace(c[:,1].min(),c[:,1].max(),24)
                w = np.exp(-.5*((grid[:,None]-c[:,1])/h)**2)
                line = (w@c)/w.sum(1)[:,None]
                axis = unit(line[:-1]-line[1:])[np.clip(np.searchsorted(grid,c[:,1])-1,0,len(grid)-2)]
            elif name=='footwear':
                axis[:] = [1.,0.,0.]
                sole = c[:,1]<c[:,1].min()+.23*np.ptp(c[:,1])
                rim = sole & (abs(n[:,1])<.85)
                axis[rim] = unit(np.cross(n[rim],[0.,1.,0.]))
            tangent = axis-(axis*n).sum(1)[:,None]*n
            valid = np.linalg.norm(tangent,axis=1)>.2
            basis = np.repeat(tangent[:,None],3,axis=1)
            if name=='lower_body':
                basis[:,1] = np.cross(n,axis)
            mapped = basis@np.linalg.pinv(e)@(uv[ids,1:]-uv[ids,:1])
            valid &= np.linalg.norm(mapped,axis=2).min(1)>1e-15
            out[ids[valid]] = unit(mapped[valid])
    return out


def garment_turn(old, trial, axes):
    jac = np.linalg.solve(old[:,1:]-old[:,:1],trial[:,1:]-trial[:,:1])
    moved = axes@jac
    return float(np.rad2deg(np.max(abs(np.arctan2(
        axes[...,0]*moved[...,1]-axes[...,1]*moved[...,0],(axes*moved).sum(2))))))


def _natural_crease_mask(v, faces, corners):
    """Measure the same geometric fold for body and crown candidate search."""
    a, b, c = v[faces].transpose(1, 0, 2)
    normals = np.cross(b-a, c-a)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-30)
    pairs = normals[corners[:, 0] // 3]
    return np.sum(pairs[:, 0]*pairs[:, 1], axis=1) < np.cos(np.deg2rad(40))


def uv_island_count(layout, faces, edges, adjacent):
    """Count face charts for a full layout using the project's corner contract."""
    from tools.uv import uv_seam_metrics as metrics
    corners = np.arange(len(faces)*3, dtype=int).reshape(-1, 3)
    return len(np.unique(metrics.chart_id(faces, corners, layout.reshape(-1, 2), edges, adjacent)))
