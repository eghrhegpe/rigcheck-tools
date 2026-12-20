# -*- coding: utf-8 -*-
"""uv_island_prog.py — progressive_weld 状态机与切口交换/滑动焊缝原语。"""
from tools.uv import uv_params as _uv_params
from tools.uv.uv_island_base import (
    _natural_crease_mask,
    area,
    cone_step,
    np,
    panels,
    positive_step,
    slit_candidates,
)


def paid_slits(v, faces, old, paid):
    """Rank prefix welds by actual two-face gap length, excluding nonmanifold joins."""
    keys, index = np.unique(np.column_stack((faces.ravel(), old.reshape(-1, 2))),
                            axis=0, return_inverse=True)
    corners = index.reshape(-1, 3)
    rows = []
    for edge, pair in zip(*panels.metrics.build_edges(faces)):
        if len(pair) != 2 or tuple(sorted(edge)) not in paid:
            continue
        ends = [[corners[i, np.argmax(faces[i] == x)] for i in pair] for x in edge]
        if np.max(abs(keys[np.array(ends)[:, 0], 1:] - keys[np.array(ends)[:, 1], 1:])) > 1e-4:
            rows.append((ends, np.linalg.norm(v[edge[0]] - v[edge[1]])))
    if not rows:
        return
    pairs = np.array([p for p, _ in rows])
    lengths = np.array([s for _, s in rows])
    options = {}
    for path in slit_candidates(faces, old, paths_only=True):
        for n in sorted({len(path), len(path)*3//4, len(path)//2, len(path)//4, 2, 1}):
            if not 0 < n <= len(path):
                continue
            subset = tuple(sorted(path[:n]))
            remap = np.arange(len(keys))
            for x, y in subset:
                remap[y] = x
            closed = (remap[pairs[:, :, 0]] == remap[pairs[:, :, 1]]).all(axis=1)
            if closed.any():
                options[subset] = float(lengths[closed].sum())
    for subset, gain in sorted(options.items(), key=lambda p: -p[1]):
        remap = np.arange(len(keys))
        for x, y in subset:
            remap[y] = x
        yield gain, np.unique(remap[corners], return_inverse=True)[1].reshape(-1, 3)


def root_turn_ok(before, after):
    """Reject new backwards samples even when area-weighted averages improve."""
    if before.shape != after.shape:
        return False
    turn = np.angle(np.exp(1j*(after-before)))
    return bool(before.size and np.max(abs(turn)) <= np.deg2rad(15)
                and not np.any((abs(before) <= np.pi/2) & (abs(after) > np.pi/2)))


def crown_moves(v, faces, old, paid, budget, depth=0):
    """Joint slit closures or a shorter release on a natural crease."""
    import uv_cut_relocation as cut
    mesh, edges, corners = cut.network(faces, old, paid)
    if not edges:
        return
    crease = _natural_crease_mask(v, faces, corners)
    lengths = np.linalg.norm(np.diff(v[edges], axis=1)[:, 0], axis=1)
    if depth:
        ctx = cut.CutPathContext(faces, old, mesh, corners, lengths, crease)
        for gain, top, count in cut.crease_paths(ctx, depth, budget):
            yield gain, top, f'path_{count}'
        return
    for kind, top, closed, k in cut.proposals(faces, old, edges, corners, mesh, lengths,
                                               budget, release_mask=crease):
        gain = lengths[closed].sum() - (lengths[k] if k is not None else 0.)
        yield float(gain), top, kind


_PROGRESSIVE_WELD_DEFAULTS = {
    "steps": 12, "area_floor": 0., "tangent": 0.,
    "independent": False, "patch": None,
}
normalize_progressive_weld_params = _uv_params.make_param_normalizer(
    _PROGRESSIVE_WELD_DEFAULTS, "progressive_weld")
_PROGRESSIVE_WELD_LEGACY_KEYS = (
    "steps", "area_floor", "tangent", "independent", "patch",
)


class _ProgressiveWeldState:
    """渐进焊缝一次求解的约束、patch 预算与当前坐标。"""

    def __init__(self, geometry, log, cfg):
        top, old, axis, forward = geometry
        self.old = old; self.axis = axis; self.forward = forward
        self.log = log; self.cfg = cfg; self.valid = False
        self._prepare_geometry(top)
        if self.valid and cfg["patch"] is not None:
            self._prepare_patch()

    def _prepare_geometry(self, top):
        old = self.old
        keys = np.column_stack((top.ravel(),old.reshape(-1,2)))
        unique, flat = np.unique(keys,axis=0,return_inverse=True)
        mesh = flat.reshape(top.shape)
        _, first, group = np.unique(unique[:,0],return_index=True,return_inverse=True)
        duplicate = np.flatnonzero(first[group]!=np.arange(len(unique)))
        if not len(duplicate):
            self.log['stop'] = 'no closure'
            return
        base = old[:,1:]-old[:,:1]
        scale = np.sqrt(np.median(np.linalg.det(base)))
        inv = np.linalg.inv(base/scale)
        pos = (unique[:,1:]-old[0,0])/scale
        target = first[group[duplicate]]
        gap = pos[duplicate]-pos[target]
        n = pos.size
        idx = (mesh[:,:,None]*2+np.arange(2)).reshape(-1,6)
        self.mesh = mesh; self.first = first; self.duplicate = duplicate
        self.base = base; self.scale = scale; self.inv = inv
        self.pos = pos; self.target = target; self.gap = gap
        self.n = n; self.idx = idx
        axis = self.axis
        normal = axis[:,::-1]*[-1.,1.]
        slope = np.tan(np.deg2rad(14.5))
        down = np.zeros((len(mesh),2,2))
        down[:,:,1] = self.forward
        planes = [axis[:,:,None]*(sign*normal-slope*axis)[:,None,:] for sign in (-1,1)]+[down]
        from scipy.sparse import coo_matrix, vstack
        cone = vstack([self._matrix(p) for p in planes]).tocsr()
        cone = cone[np.concatenate([np.any(p!=0,axis=(1,2)) for p in planes])]
        pair = np.stack((duplicate,target),axis=1)
        cols = (pair[:,None,:]*2+np.arange(2)[None,:,None]).reshape(-1,2)
        equality = coo_matrix((np.tile([1.,-1.],len(cols)),(np.repeat(np.arange(len(cols)),2),cols.ravel())),
                              shape=(len(cols),n)).tocsr()
        self.normal = normal; self.cone = cone; self.cols = cols
        self.equality = equality; self.valid = True

    def _matrix(self, planes):
        from scipy.sparse import coo_matrix
        grad = self.inv.transpose(0,2,1) @ planes
        basis = np.concatenate((-grad.sum(1,keepdims=True),grad),axis=1).reshape(-1,6)
        return coo_matrix((basis.ravel(),(np.repeat(np.arange(len(self.mesh)),6),self.idx.ravel())),
                          shape=(len(self.mesh),self.n)).tocsr()

    def _edges(self, p):
        return p[self.mesh[:,1:]]-p[self.mesh[:,:1]]

    def _prepare_patch(self):
        from scipy.sparse import vstack
        pair_ids, ring, budget, limit = self.cfg["patch"]
        area = np.linalg.det(self.base)[ring]
        area /= area.sum()
        inv = self.inv
        def stencil(w):
            return self._matrix(np.broadcast_to(w,inv.shape))
        # Bound differences of deformation gradients across the shared edge.
        blocks = []
        bounds = []
        for w in np.eye(4).reshape(4,2,2):
            x,y = stencil(w)[pair_ids]
            blocks.extend([x-y,y-x])
            bounds.extend([.08,.08])
        if limit:
            # |anti-conformal part| <= k * trace/2 implies condition <= limit.
            # Circumscribe the norm by eight supporting directions with inset.
            k = (limit-1)/(limit+1)*np.cos(np.pi/8)
            for t in np.arange(8)*np.pi/4:
                a,b = np.cos(t),np.sin(t)
                blocks.append(stencil([[a-k,b],[b,-a-k]])[pair_ids])
                bounds.extend([0.,0.])
        self.patch_ring = ring; self.patch_budget = budget; self.patch_limit = limit
        self.pair_ids = pair_ids; self.patch_area = area
        self.fixed = vstack(blocks).tocsr(); self.bounds = bounds

    def solve(self):
        from scipy.optimize import linprog
        from scipy.sparse import coo_matrix, vstack, eye, hstack
        cfg = self.cfg; log = self.log
        inv = self.inv; axis = self.axis; cone = self.cone
        equality = self.equality; cols = self.cols; gap = self.gap
        duplicate = self.duplicate; target = self.target; pos = self.pos
        n = self.n; mesh = self.mesh; normal = self.normal
        scale = self.scale; old = self.old; first = self.first
        area_floor = cfg["area_floor"]; tangent = cfg["tangent"]
        independent = cfg["independent"]; has_patch = cfg["patch"] is not None
        if has_patch:
            area = self.patch_area; ring = self.patch_ring
            budget = self.patch_budget; limit = self.patch_limit
            pair_ids = self.pair_ids; fixed = self.fixed; bounds = self.bounds
        progress = 0.
        log['path'] = []
        for _ in range(cfg["steps"]):
            e = self._edges(pos)
            jac = inv @ e
            det = np.linalg.det(jac)
            slack = -(cone @ pos.ravel())
            if np.any(slack<=0) or np.any(det<=0):
                log['stop'] = 'invalid start'
                return None
            a,b,c,d = jac.reshape(-1,4).T
            derivative = self._matrix(np.stack((d,-c,-b,a),axis=1).reshape(jac.shape))
            # Maximise simultaneous progress with an L1 displacement tie-break.
            eye_n = eye(n,format='csr')
            constraints = vstack((cone,-derivative,derivative)).tocsr()
            A = vstack((hstack((constraints,coo_matrix((constraints.shape[0],n+1)))),
                        hstack((eye_n,-eye_n,coo_matrix((n,1)))),
                        hstack((-eye_n,-eye_n,coo_matrix((n,1))))))
            # Within the active band forbid outward normal motion, leaving tangent
            # and inward displacements free. Reserve area relative to each rest face.
            normal_budget = np.minimum(slack*.95,np.maximum(0.,slack-tangent))
            reserve = min(.025,area_floor*.2,(1-area_floor)*.5)
            rhs = np.r_[normal_budget,(det-area_floor-reserve)*.6,det*.8,np.zeros(2*n)]
            if has_patch:
                extra = fixed
                room = np.asarray(bounds)-fixed@pos.ravel()
                if budget:
                    # Neighbours may give up area together, without individual equalities.
                    extra = vstack([fixed,-(derivative[ring].T@area)[None,:]])
                    room = np.r_[room,.6*(area@det[ring]-budget-.005)]
                A = vstack([A,hstack((extra,coo_matrix((len(room),n+1))))])
                rhs = np.r_[rhs,room]
            eq = hstack((equality,coo_matrix((len(cols),n)),gap.reshape(-1,1)))
            beq = np.zeros(len(cols))
            if independent:
                # Bound the remaining L-infinity gap per pair. Corners may slide
                # laterally or finish early, but all copies coincide at progress 1.
                radius = np.repeat(np.max(abs(gap),axis=1),2)
                residual = equality @ pos.ravel()
                block = hstack((equality,coo_matrix((len(cols),n))))
                A = vstack([A]+[hstack((sign*block,radius[:,None])) for sign in (-1,1)])
                rhs = np.r_[rhs,radius*(1-progress)+residual,radius*(1-progress)-residual]
                eq = beq = None
            res = linprog(np.r_[np.zeros(n),np.full(n,1e-5/n),-1.],A_ub=A,b_ub=rhs,
                          A_eq=eq,b_eq=beq,method='highs',
                          bounds=[(-2.,2.)]*n+[(0,None)]*n+[(0,min(.25,1-progress))])
            if not res.success or res.x[-1]<1e-7:
                log['stop'] = 'stalled'
                return None
            move = res.x[:n].reshape(-1,2)
            closing = progress+res.x[-1]>=1-1e-10
            if closing:
                move[duplicate] = pos[target]+move[target]-pos[duplicate]
            step = min(positive_step(jac, inv@self._edges(move),area_floor) if area_floor else positive_step(e,self._edges(move)),
                       cone_step(slack,-(cone@move.ravel())))
            if has_patch:
                while step>1e-9:
                    trial = pos+step*move
                    g = inv@self._edges(trial)
                    if (area@np.linalg.det(g[ring]) >= budget and
                            np.all(fixed@trial.ravel() <= np.asarray(bounds)+1e-8) and
                            (not limit or np.linalg.cond(g[pair_ids]).max()<=limit+1e-7)):
                        break
                    step *= .5
            if area_floor and step*res.x[-1]<1e-7:
                log['stop'] = 'area boundary'
                return None
            pos += step*move
            progress += step*res.x[-1]
            if closing and step==1:
                pos[duplicate] = pos[target]
            q = self._edges(pos)
            turn = np.einsum('fi,fij->fj',axis,inv@q)
            angle = np.abs(np.arctan2(np.sum(turn*normal,axis=1),np.sum(turn*axis,axis=1)))
            minimum = float(np.linalg.det(q).min()*scale**2)
            ratio = float(np.linalg.det(inv@q).min())
            if minimum<=1e-14 or ratio<=area_floor or np.any(cone@pos.ravel()>=0) or angle.max()>np.deg2rad(14.5):
                log['stop'] = 'numerical guard'
                return None
            log['path'].append(dict(progress=float(progress),min_area2=minimum,max_turn=float(np.degrees(angle.max()))))
            if tangent or area_floor:
                log['path'][-1].update(min_ratio=ratio,active=int(np.sum(slack<=tangent+1e-9)),
                    worst_gap=float(np.max(abs(equality@pos.ravel())/np.repeat(np.max(abs(gap),axis=1),2))),
                    weakest=int(np.argmin(np.linalg.det(inv@q))))
            if has_patch:
                g = inv@q
                log['path'][-1].update(ring_area=float(area@np.linalg.det(g[ring])),
                    pair_area=np.linalg.det(g[pair_ids]).tolist(),
                    pair_condition=float(np.linalg.cond(g[pair_ids]).max()),
                    gradient_jump=float(abs(g[pair_ids[0]]-g[pair_ids[1]]).max()))
            if closing and step==1:
                log['stop'] = 'closed'
                return pos[first]*scale+old[0,0]
        log['stop'] = 'step limit'
        return None


def progressive_weld(top, old, axis, forward, log, *legacy, **options):
    """Keep old UV copies distinct until their gaps reach zero on a safe path.

    Optional configuration accepts a params mapping or keyword overrides; legacy
    positional arguments remain supported in their original order.
    """
    params = options.pop("params", None)
    cfg = normalize_progressive_weld_params(params, **options)
    if len(legacy) > len(_PROGRESSIVE_WELD_LEGACY_KEYS):
        raise TypeError('progressive_weld() takes at most %d positional config arguments' % len(_PROGRESSIVE_WELD_LEGACY_KEYS))
    for key in _PROGRESSIVE_WELD_LEGACY_KEYS[:len(legacy)]:
        if key in options or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("progressive_weld() got multiple values for argument '%s'" % key)
    for key, value in zip(_PROGRESSIVE_WELD_LEGACY_KEYS, legacy):
        cfg[key] = value
    if not (0 <= cfg["area_floor"] < 1 and 0 <= cfg["tangent"] < 1):
        raise ValueError('invalid continuation bounds')
    state = _ProgressiveWeldState((top, old, axis, forward), log, cfg)
    if not state.valid:
        return None
    return state.solve()

def cone_linear_status(top, old, axis, flow):
    """Necessary condition only. Homogeneous strict half-planes can scale to unit slack."""
    from scipy.optimize import linprog
    from scipy.sparse import coo_matrix
    normal = axis[:,::-1]*[-1.,1.]
    slope = np.tan(np.deg2rad(14.5))
    planes = [axis[:,:,None]*(sign*normal-slope*axis)[:,None,:] for sign in (-1,1)]
    down = np.zeros_like(planes[0])
    down[:,:,1] = flow
    inv = np.linalg.inv(old[:,1:]-old[:,:1])
    grad = inv.transpose(0,2,1) @ np.stack(planes+[down])
    basis = np.concatenate((-grad.sum(2,keepdims=True),grad),axis=2).reshape(-1,6)
    idx = np.tile((top[:,:,None]*2+np.arange(2)).reshape(-1,6),(3,1))
    ok = np.any(basis!=0,axis=1)
    vals = basis[ok]/np.linalg.norm(basis[ok],axis=1)[:,None]
    matrix = coo_matrix((vals.ravel(),(np.repeat(np.arange(len(vals)),6),idx[ok].ravel())),
                        shape=(len(vals),2*(top.max()+1))).tocsr()
    res = linprog(np.zeros(matrix.shape[1]),A_ub=matrix,b_ub=-np.ones(len(vals)),
                  bounds=(None,None),method='highs')
    return int(res.status)


def cone_releases(v, faces, old, mesh, paid, hit, gain, report):
    """Try the existing path and nearby paid creases without reopening welded seams."""
    import uv_cut_relocation as cut
    base, edges, corners = cut.network(faces, old, paid)
    a,b,c = v[faces].transpose(1,0,2)
    n = np.cross(b-a,c-a)
    n /= np.maximum(np.linalg.norm(n,axis=1,keepdims=True),1e-30)
    pair = n[corners[:,0]//3]
    angle = np.degrees(np.arccos(np.clip(np.sum(pair[:,0]*pair[:,1],axis=1),-1,1)))
    length = np.linalg.norm(np.diff(v[edges],axis=1)[:,0],axis=1)
    def split(top):
        return (np.diff(top.ravel()[corners],axis=2)!=0).any((1,2))
    opened = split(mesh)
    near = np.unique(faces[np.isin(faces,faces[hit]).any(1)])
    mask = (angle>40) & ~opened & ~split(base) & np.isin(edges,near).any(1)
    report['nearby'] = [dict(edge=list(map(int,edges[j])),mm=float(length[j]*1000),fold=float(angle[j]))
                        for j in np.flatnonzero(mask)]
    yield mesh, gain, None
    for j in np.flatnonzero(mask & (length < gain)):
        top = cut.release(mesh,mesh.ravel()[corners[j,:,0]])
        if np.array_equal(np.flatnonzero(split(top)!=opened),[j]):
            yield top, float(gain-length[j]), list(map(int,edges[j]))


    # Pay for a different crease by closing one edge of the proposed release.
    for k in np.flatnonzero(opened & ~split(base)):
        joined = cut.join(mesh,mesh.ravel()[corners[k]])
        for j in np.flatnonzero(mask & (length < gain+length[k])):
            top = cut.release(joined,joined.ravel()[corners[j,:,0]])
            if set(np.flatnonzero(split(top)!=opened)) == {j,k}:
                yield top, float(gain+length[k]-length[j]), dict(
                    open=list(map(int,edges[j])), close=list(map(int,edges[k])))


def patch_weld(mesh, old, axis, forward, trace, ids, xyz, locate=False):
    """Discover a continuous flat neighbour of the weakest face on the sliding path."""
    runs = trace['runs'] = []
    def solve(patch):
        run = dict(area_floor=.001,tangent=.0005,independent=True,path=[])
        if patch is not None:
            run.update(budget=patch[2],condition_limit=patch[3])
        runs.append(run)
        seed = progressive_weld(mesh,old,axis,forward,run,steps=64,area_floor=.001,
                                tangent=.0005,independent=True,patch=patch)
        for step in run['path']:
            step['weakest_face'] = int(ids[step['weakest']])
        return seed
    seed = solve(None)
    if locate and seed is not None:
        trace['stop'] = 'no collapse'
        return None
    if seed is not None or not runs[0]['path']:
        trace['stop'] = runs[0]['stop']
        return seed
    i = runs[0]['path'][-1]['weakest']
    a,b,c = xyz.transpose(1,0,2)
    normal = np.cross(b-a,c-a)
    normal /= np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1e-30)
    keys = np.unique(np.column_stack((mesh.ravel(),old.reshape(-1,2))),axis=0,
                     return_inverse=True)[1].reshape(mesh.shape)
    dot = normal@normal[i]
    near = np.flatnonzero((np.isin(keys,keys[i]).sum(1)==2)&(dot>=np.cos(np.deg2rad(3))))
    if not len(near):
        trace['stop'] = 'no coplanar neighbour'
        return None
    pair = np.array([i,near[dot[near].argmax()]])
    ring = np.flatnonzero(np.isin(keys,keys[pair]).any(1))
    trace.update(patch_faces=ids[pair].tolist(),ring_faces=ids[ring].tolist())
    if locate:
        return pair,ring
    for budget,limit in ((0.,0),(.5,0),(.5,8),(.5,32),(.25,64),(0.,128)):
        seed = solve((pair,ring,budget,limit))
        if seed is not None:
            trace['stop'] = 'closed'
            return seed
    trace['stop'] = 'no closure'
    return None


def exchange_weld(v, faces, old, paid, mesh, axis, forward, trace, ids):
    """Find the collapse on the reference move, then restart each exchange from old UV."""
    import uv_cut_relocation as cut
    patch = patch_weld(mesh,old,axis,forward,trace,ids,v[faces],locate=True)
    if patch is None:
        return
    pair,ring = patch
    trace['exchanges'] = []
    for net,top,info in cut.crease_exchange(v,faces,old,paid,ring,trace):
        trace['exchanges'].append(info)
        info['linear_status'] = cone_linear_status(top,old,axis,forward)
        if info['linear_status']==2:
            continue
        info['runs'] = []
        for limit,band in ((8,.0005),(8,0.),(16,.0005)):
            run = dict(condition_limit=limit,budget=.5,tangent=band,path=[])
            info['runs'].append(run)
            seed = progressive_weld(top,old,axis,forward,run,steps=192,area_floor=.001,
                                    tangent=band,independent=True,patch=(pair,ring,.5,limit))
            for step in run['path']:
                step['weakest_face'] = int(ids[step.pop('weakest')])
            if seed is not None:
                yield net,top,seed,(pair,ring,limit),info,run
    trace['stop'] = 'exhausted'


def exchange_valid(old, trial, patch, info):
    pair,ring,limit = patch
    base = old[:,1:]-old[:,:1]
    g = np.linalg.solve(base,trial[:,1:]-trial[:,:1])
    det = np.linalg.det(g)
    weights = np.linalg.det(base)[ring]
    info.update(final_ring=float(np.average(det[ring],weights=weights)),
                final_condition=float(np.linalg.cond(g[pair]).max()),
                final_jump=float(abs(g[pair[0]]-g[pair[1]]).max()))
    return (det.min()>.001 and info['final_ring']>=.5 and
            info['final_condition']<=limit and info['final_jump']<=.08000001)


def sliding_weld(mesh, old, axis, forward, trace, ids):
    """Compare synchronous and sliding paths. Only a fully closed path can seed ARAP."""
    trace['runs'] = []
    for floor, band, free in ((.16,.002,True),(.05,.002,True),(.01,.002,True),
                              (.01,.002,False),(.01,0.,True),(.005,.001,True),(.002,.0005,True),
                              (.001,.0005,True)):
        run = dict(area_floor=floor, tangent=band, independent=free)
        trace['runs'].append(run)
        seed = progressive_weld(mesh,old,axis,forward,run,steps=64 if floor<=.002 else 32,area_floor=floor,
                                tangent=band,independent=free)
        for step in run['path']:
            step['weakest_face'] = int(ids[step.pop('weakest')])
        if seed is not None:
            trace['stop'] = 'closed'
            return seed
    trace['stop'] = 'no closure'
    return None
