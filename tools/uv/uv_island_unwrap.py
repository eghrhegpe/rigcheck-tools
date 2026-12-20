# -*- coding: utf-8 -*-
"""uv_island_unwrap.py — 手/躯干/腿/面部重铺与局部重展开。"""
from pathlib import Path
from tools.uv.uv_island_base import area, np, panels, plan, winding_ok
from tools.uv.uv_island_slitcap import manifold_fans


def palm_cuts(p, q, penalty):
    '''Split a flat T-pose hand along its dorsal/palmar silhouette.'''
    tri = np.asarray(p)[q]
    normal = np.cross(tri[:, 1]-tri[:, 0], tri[:, 2]-tri[:, 0])
    from scipy.sparse import csr_matrix
    from scipy.sparse.csgraph import maximum_flow, breadth_first_order
    edges, adj = panels.metrics.build_edges(np.asarray(q))[:2]
    pairs = [(tuple(e), i, j) for e, a in zip(edges, adj) if len(a) == 2 for i,j in [a]]
    n = len(q)
    lengths = np.linalg.norm(tri[:, 0] - tri[:, 1], axis=1)
    scale = np.median(lengths)
    if scale <= 0:
        raise ValueError("invalid hand scale")
    # Unary costs measure projected area. Dual edges charge for cut length.
    rows = [(n,i,w) if w > 0 else (i,n+1,-w) for i,w in enumerate(normal[:,1]/scale**2)]
    for (a,b),i,j in pairs:
        cost = penalty*np.linalg.norm(np.asarray(p[a])-p[b])/scale
        rows.extend([(i,j,cost),(j,i,cost)])
    x,y,w = zip(*rows)
    graph = csr_matrix(((np.array(w)*10000).astype(int),(x,y)), shape=(n+2,n+2))
    residual = graph - maximum_flow(graph,n,n+1).flow
    residual.eliminate_zeros()
    side = np.zeros(n+2,bool)
    side[breadth_first_order(residual,n,return_predecessors=False)] = True
    return {e for e,i,j in pairs if side[i]!=side[j]}


def unwrap_hands(v, f, ids, layout, weights, work, blender, limit):
    return unwrap_silhouette(v, f, ids, layout, weights, work, blender, limit, axis=1)


def unwrap_silhouette(v, f, ids, layout, weights, work, blender, limit, axis):
    import uv_semantic_seam as seam
    active = ids[weights[ids] > 0]
    if not len(active):
        raise ValueError('no usable silhouette')
    p, q, _ = seam.build_local_mesh(v, f, active)
    path = work / 'silhouette.obj'
    options = []
    for penalty in (1., 2., 3.):
        cut = palm_cuts(np.asarray(p)[:, [0, axis, 3-axis]], q, penalty)
        if cut:
            length = sum(np.linalg.norm(np.asarray(p[i])-p[j]) for i,j in sorted(cut))
            options.append((float(length), penalty, cut))
    for rank, (length, penalty, cut) in enumerate(sorted(options), 1):
        seam.run_blender_lscm_unwrap(p, q, cut, str(path), method='MINIMUM_STRETCH', blender=blender)
        _, faces, corners, tex = panels.metrics.load_obj(path)
        if not np.array_equal(faces, q):
            raise ValueError('silhouette unwrap changed face order')
        trial = tex[corners]
        if panels.acceptable(weights[active], trial, limit) and winding_ok(v, f[active], trial):
            layout[active] = (trial - trial.mean((0, 1))) * np.sqrt(area(layout[active]) / area(trial))
            return dict(accepted=1, rank=rank, candidates=len(options), penalty=penalty,
                        length=length, preserved=len(ids)-len(active))
    raise ValueError('no valid silhouette unwrap')


def torso_paths(p, q, visible=frozenset()):
    """Connect neckline, cuffs and hem on a Y-up shirt, including isolated triangular holes."""
    import uv_semantic_seam as seam
    counts, edges, boundary = seam.edge_info(q)
    loops = seam.boundary_loops(p, boundary)
    pin = [ring for ring in loops if len(ring) == 3]
    loops = [ring for ring in loops if len(ring) != 3]
    if len(loops) != 4 or len(p) - len(edges) + len(q) != -2 - len(pin) or max(counts.values()) > 2:
        return
    left, hem, neck, right = sorted(loops, key=lambda ring: p[ring, 2].mean())
    if p[hem, 1].mean() > p[neck, 1].mean():
        hem, neck = neck, hem
    if not (p[left, 2].max() < p[neck, 2].mean() < p[right, 2].min()):
        return
    mid = p[neck, 2].mean()
    height = np.ptp(p[:, 1])
    if height <= 0 or p[hem, 1].max() >= p[neck, 1].min():
        return
    def route(a, b, axis, target, strength):
        def cost(i, j):
            delta = ((p[i, axis] + p[j, axis]) / 2 - target) / height
            exposure = 4 if tuple(sorted((i, j))) in visible else 0
            return np.linalg.norm(p[i] - p[j]) * (1 + exposure + strength * delta**2)
        return set(seam.dijkstra_seam(p, edges, cost, a, b)[0])
    back = route(min(hem, key=lambda i: p[i, 0] + abs(p[i, 2]-mid)),
                 min(neck, key=lambda i: p[i, 0] + abs(p[i, 2]-mid)), 2, mid, 120)
    extra = set()
    for ring in pin:
        _, i, j = min((np.linalg.norm(p[i]-p[j]), i, j) for i in ring for j in hem)
        extra.update(route(i, j, 0, p[i, 0], 0))
    seen = set()
    for bias in (0., -.05, .05, .09):
        sides, shoulders = set(), []
        for sign, arm in ((-1, left), (1, right)):
            x = p[arm, 0].mean() + bias * height
            bottom = min(hem, key=lambda i: abs(p[i, 0]-x) - sign*p[i, 2])
            pit = min(arm, key=lambda i: p[i, 1])
            sides.update(route(bottom, pit, 0, x, 150))
            collar = max(neck, key=lambda i: sign*p[i, 2] + .4*p[i, 1])
            top = max(arm, key=lambda i: p[i, 1])
            shoulders.append(route(collar, top, 1, p[:, 1].max(), 150))
        for name, cut in [('side', sides | shoulders[0] | shoulders[1]),
                          ('single', sides | shoulders[0]), ('rear', sides | back),
                          ('back', back | shoulders[0] | shoulders[1])]:
            cut.update(extra)
            key = frozenset(cut)
            if key not in seen:
                seen.add(key)
                yield float(sum(np.linalg.norm(p[i]-p[j]) for i, j in cut)), name, bias, sorted(cut)


def unwrap_torso(v, f, ids, layout, weights, work, blender, limit):
    import uv_semantic_seam as seam
    # Leave zero-area source triangles untouched. Their UVs still undergo full atlas audit.
    active = ids[weights[ids] > 0]
    if not len(active):
        raise ValueError('no usable torso')
    p, q, _ = seam.build_local_mesh(v, f, active)
    unit = 1000. if np.abs(v).max() < 10 else 1.
    vis = panels.metrics.visible_faces(v[:, [2, 1, 0]] * [-unit, unit, unit], f)[0][active]
    edges, adjacent = panels.metrics.build_edges(np.asarray(q))[:2]
    visible = {tuple(edge) for edge, pair in zip(edges, adjacent) if len(pair) == 2 and vis[pair].all()}
    options = sorted(torso_paths(p, q, visible))
    for rank, (length, name, bias, cut) in enumerate(options, 1):
        path = str(work / 'shirt.obj')
        seam.run_blender_lscm_unwrap(p, q, cut, path, method='MINIMUM_STRETCH', blender=blender)
        _, faces, corners, tex = panels.metrics.load_obj(Path(path))
        if not np.array_equal(faces, q):
            raise ValueError('unwrap changed face order')
        trial = tex[corners]
        if not panels.acceptable(weights[active], trial, limit) or not winding_ok(v, f[active], trial):
            continue
        scale = np.sqrt(area(layout[active]) / area(trial))
        layout[active] = (trial - trial.mean((0, 1))) * scale
        return dict(accepted=1, candidates=len(options), rank=rank, length=length,
                    pattern=name, bias=bias, preserved=len(ids)-len(active))
    raise ValueError('no valid torso unwrap')


def leg_paths(p, q):
    """Y up, +X front. Require a single pants shell with two ankles and a waist."""
    import uv_semantic_seam as seam
    counts, edges, boundary = seam.edge_info(q)
    if len(p) - len(edges) + len(q) != -1 or max(counts.values(), default=0) > 2:
        return
    loops = sorted(seam.boundary_loops(p, boundary), key=lambda ring: p[ring, 1].mean())
    if len(loops) != 3 or len(boundary) != sum(map(len, loops)):
        return
    left, right, waist = loops
    height = np.ptp(p[:, 1])
    if height <= 0 or max(p[left + right, 1]) > p[:, 1].min() + .15 * height:
        return
    if min(p[waist, 1]) < p[:, 1].max() - .15 * height:
        return
    mid = (p[:, 2].min() + p[:, 2].max()) / 2
    if (p[left, 2].mean() - mid) * (p[right, 2].mean() - mid) >= 0:
        return
    axes = []
    for foot in (left, right):
        side = np.sign(p[foot, 2].mean() - mid)
        coefs, _ = seam.fit_axis_centerline(p[(p[:, 2] - mid) * side > 0])
        axes.append((foot, side, seam.axis_theta_fn(p, coefs)))
    seen = set()
    for fraction in (.25, .125, .375, .5):
        offset = np.ptp(p[waist, 2]) * fraction
        for penalty in (.1, .5, 3.):
            cut = set()
            for foot, side, theta in axes:
                target = min(waist, key=lambda i: p[i, 0] + 2 * abs(p[i, 2] - mid - side * offset))
                cut.update(seam.tube_seam(p, q, foot, [target], theta, np.pi, edges, penalty)[0])
            key = frozenset(cut)
            if key and key not in seen:
                seen.add(key)
                length = sum(np.linalg.norm(p[a] - p[b]) for a, b in cut)
                yield float(length), fraction, penalty, sorted(cut)


def unwrap_legs(v, f, ids, layout, weights, work, blender, limit):
    import uv_semantic_seam as seam
    if not len(ids):
        raise ValueError('no lower body shell')
    p, q, _ = seam.build_local_mesh(v, f, ids)
    _, adjacent = panels.metrics.build_edges(np.asarray(q))
    _, sizes = panels.components(len(q), [pair for pair in adjacent if len(pair) == 2])
    if len(sizes) != 1:
        raise ValueError('expected one connected lower body')
    options = sorted(leg_paths(p, q))
    for rank, (length, fraction, penalty, cut) in enumerate(options, 1):
        path = str(work / 'legs.obj')
        seam.run_blender_lscm_unwrap(p, q, cut, path, method='MINIMUM_STRETCH', blender=blender)
        _, faces, corners, tex = panels.metrics.load_obj(Path(path))
        if not np.array_equal(faces, q):
            raise ValueError('unwrap changed face order')
        trial = tex[corners]
        if not panels.acceptable(weights[ids], trial, limit) or not winding_ok(v, f[ids], trial):
            continue
        roots, _ = panels.metrics.up.uv_topo_face_labels(
            (faces + 1).tolist(), (corners + 1).tolist(), tex.tolist(), len(p))
        if len(set(roots)) != 1:
            continue
        scale = np.sqrt(area(layout[ids]) / area(trial))
        layout[ids] = (trial - trial.mean((0, 1))) * scale
        return dict(accepted=1, candidates=len(options), rank=rank, length=length,
                    waist_fraction=fraction, penalty=penalty)
    raise ValueError('no valid posterior leg unwrap')


def face_frame(points, tri, visible):
    """Fit a shared upright frame from visible +X-facing projected triangles."""
    front = points[:, :, [2, 1]] * [-1., 1.]
    basis = front[:, 1:] - front[:, :1]
    area = np.linalg.det(basis)
    keep = visible & (area > 1e-15)
    if not keep.any():
        raise ValueError('no visible front-facing triangles')
    jac = np.linalg.solve(basis[keep], (tri[:, 1:] - tri[:, :1])[keep])
    theta = np.arctan2(jac[:, 0, 1]-jac[:, 1, 0], jac[:, 0, 0]+jac[:, 1, 1])
    weight = area[keep]
    turn = np.angle(np.sum(weight*np.exp(1j*theta)))
    def error(t):
        return float(np.average(abs(np.angle(np.exp(1j*t), deg=True)), weights=weight))
    c, s = np.cos(turn), np.sin(turn)
    return tri @ np.array([[c, -s], [s, c]]), error(theta), error(theta-turn)


def relax_extremes(tex, corners, weights):
    """Relieve extreme signed areas with a fixed-frame edge displacement cost."""
    from scipy.optimize import minimize
    old = tex[corners]
    scale = np.median(np.linalg.det(old[:, 1:]-old[:, :1])/weights)
    target = weights * scale
    if scale <= 0:
        return old

    def energy(x):
        tri = x.reshape(-1, 2)[corners]
        edges = tri[:, 1:]-tri[:, :1]
        ratio = np.linalg.det(edges)/target
        excess = ratio - np.clip(ratio, .21, 4.8)
        delta = tri-old
        diff = delta-delta.mean(axis=1, keepdims=True)
        grad = diff/target[:, None, None]
        cofactor = (np.roll(tri, -1, axis=1)-np.roll(tri, 1, axis=1))[:, :, ::-1]*[1., -1.]
        grad += (100*excess/target)[:, None, None]*cofactor
        acc = np.zeros_like(tex)
        np.add.at(acc, corners, grad)
        return .5*(np.sum(diff**2/target[:, None, None])+100*excess@excess), acc.ravel()

    result = minimize(energy, tex.ravel(), jac=True, method='L-BFGS-B', options={'maxiter': 80})
    return result.x.reshape(-1, 2)[corners]


def replan_face(v, f, ids, layout, work, blender, limit):
    used, q = manifold_fans(f[ids])
    p = v[used]
    weights = panels.metrics.face_areas3(p, q)
    unit = 1000. if np.abs(v).max() < 10 else 1.
    vis = panels.metrics.visible_faces(v[:, [2, 1, 0]] * [-unit, unit, unit], f)[0][ids]
    exposed = {tuple(e) for e, pair in zip(*panels.metrics.build_edges(q))
               if len(pair) == 2 and vis[pair].all()}
    old = face_frame(p[q], layout[ids], vis)[1]
    path = work / 'face.obj'
    rows, best = [], None
    for axis, order in [('X', [1, 0, 2]), ('Z', [0, 2, 1])]:
        for penalty in (.7, 1.3, 2.):
            cuts = palm_cuts(p[:, order], q, penalty)
            if not cuts:
                continue
            def length(edges):
                return float(sum(np.linalg.norm(p[i]-p[j]) for i,j in sorted(edges))*unit)
            row = dict(axis=axis, penalty=penalty, cut_mm=length(cuts), visible_mm=length(cuts & exposed))
            rows.append(row)
            plan.cut.seam.run_blender_lscm_unwrap(p, q, cuts, str(path), method='MINIMUM_STRETCH', blender=blender)
            _, faces, corners, tex = panels.metrics.load_obj(path)
            if not np.array_equal(faces, q):
                raise ValueError('face unwrap changed face order')
            trial = tex[corners]
            if not panels.acceptable(weights, trial, limit):
                trial = relax_extremes(tex, corners, weights)
                row['relaxed'] = True
            trial, _, err = face_frame(p[q], trial, vis)
            row['error_deg'] = err
            if err > old or not panels.acceptable(weights, trial, limit) or not winding_ok(v, f[ids], trial):
                row['reject'] = True
                continue
            score = row['cut_mm'] + 2*row['visible_mm']
            if best is None or score < best[0]:
                best = score, trial, len(rows)-1
    if best is None:
        raise ValueError('no valid face candidate: ' + str(rows))
    layout[ids] = (best[1]-best[1].mean((0, 1))) * np.sqrt(area(layout[ids])/area(best[1]))
    return dict(accepted=1, before_deg=old, selected=best[2], candidates=rows)
