# -*- coding: utf-8 -*-
"""uv_island_local.py — local_weld 状态机与局部缝合入口。"""
from tools.uv import uv_params as _uv_params
from tools.uv.uv_island_base import (
    cone_penalty,
    direction_cones,
    nearest_rotation,
    np,
    safe_relax,
    sigma_penalty,
    tail_penalty,
)


_LOCAL_WELD_DEFAULTS = {
    "rings": 8, "arap": False, "direction_weight": 0., "growth_uv": None,
    "straighten": 0., "turn_flow": None, "seed": None, "safe": False,
    "world_area": None, "tail": None, "hard_cone": False,
    "sigma_floor": 0., "guard": None,
}
normalize_local_weld_params = _uv_params.make_param_normalizer(
    _LOCAL_WELD_DEFAULTS, "local_weld")
_LOCAL_WELD_LEGACY_KEYS = (
    "rings", "arap", "direction_weight", "growth_uv", "straighten",
    "turn_flow", "seed", "safe", "world_area", "tail", "hard_cone",
    "sigma_floor", "guard",
)


class _LocalWeldState:
    """一次 local_weld 求解的邻域、预条件与惩罚状态。"""

    def __init__(self, mesh, old, cfg):
        self.mesh = np.asarray(mesh)
        self.rest = np.asarray(old, dtype=float)
        self.cfg = cfg
        self._prepare_domain()
        if not self.active.any():
            return
        self._prepare_triangles()
        self._prepare_penalties()

    def _prepare_domain(self):
        cfg = self.cfg; mesh = self.mesh; rest = self.rest
        points = np.zeros((mesh.max()+1, 2))
        np.add.at(points, mesh, rest)
        points /= np.bincount(mesh.ravel())[:, None]
        active = np.zeros(len(points), bool)
        active[mesh[np.linalg.norm(points[mesh]-rest, axis=2) > 1e-12]] = True
        growth_uv = cfg["growth_uv"]
        if growth_uv is not None:
            if cfg["straighten"]:
                active[mesh[np.linalg.norm(growth_uv, axis=1) > 0]] = True
            active[mesh[growth_uv[:,1] > 0]] = True
        if cfg["safe"]:
            active[:] = True
        self.points = points
        self.active = active
        if not active.any():
            return
        for _ in range(cfg["rings"]):
            active[mesh[active[mesh].any(axis=1)]] = True

    def _prepare_triangles(self):
        mask = self.active[self.mesh].any(axis=1)
        tri, ref = self.mesh[mask], self.rest[mask]
        base = ref[:, 1:] - ref[:, :1]
        areas = np.linalg.det(base)
        if np.any(areas <= 1e-14):
            raise ValueError('expected positive UV area')
        scale = np.sqrt(np.median(areas))
        inv = np.linalg.inv(base / scale)
        weights = np.clip(areas / scale**2, .2, 5.)
        seed = self.cfg["seed"]
        if seed is not None:
            self.points[self.active] = seed[self.active]
        origin = self.points.copy()
        factor = None; solve_triangular = None
        if self.cfg["arap"] and self.active.sum() <= 3072:
            # Precondition with the rest-shape stiffness. Bound dense storage on large charts.
            from scipy.sparse import coo_matrix
            from scipy.linalg import solve_triangular as triangular_solver
            basis = np.concatenate((-inv.sum(axis=2, keepdims=True), inv), axis=2)
            lap = basis.transpose(0, 2, 1) @ basis * weights[:, None, None]
            ii, jj = np.broadcast_arrays(tri[:, :, None], tri[:, None, :])
            matrix = coo_matrix((lap.ravel(), (ii.ravel(), jj.ravel())), shape=(len(self.points),)*2)
            block = matrix.tocsr()[self.active][:, self.active].toarray()
            factor = np.linalg.cholesky(block + np.eye(len(block))*1e-6)
            solve_triangular = triangular_solver
        self.mask = mask; self.tri = tri; self.ref = ref; self.areas = areas
        self.scale = scale; self.inv = inv; self.weights = weights
        self.origin = origin; self.factor = factor; self.solve_triangular = solve_triangular

    def _prepare_penalties(self):
        cfg = self.cfg; mask = self.mask; tri = self.tri
        growth_uv = cfg["growth_uv"]
        down = None
        if growth_uv is not None:
            down = np.zeros((len(tri),2,2))
            down[:,:,1] = growth_uv[mask]
        self.down = down
        turn_planes = []
        turn_flow = cfg["turn_flow"]
        if turn_flow is not None:
            # Half planes bounding the transported tangent around its original direction.
            axis = turn_flow[mask]
            normal = axis[:, ::-1] * [-1., 1.]
            for sign in (-1, 1):
                bound = sign*normal - np.tan(np.deg2rad(14.5))*axis
                turn_planes.append(axis[:, :, None]*bound[:, None, :])
        self.turn_planes = turn_planes
        guard = cfg["guard"]
        self.cones = (direction_cones(self.ref, guard=None if guard is None else guard[mask])
                      if cfg["direction_weight"] else None)
        self.area_weight = 16 if cfg["arap"] else 4
        target = None
        if cfg["safe"] and cfg["world_area"] is not None:
            target = cfg["world_area"][mask]/self.areas
            target /= np.median(target)
        self.target = target

    def _edges_at(self, x):
        step = x.reshape(-1, 2)
        if self.factor is not None:
            step = self.solve_triangular(self.factor.T, step, check_finite=False)
        self.points[self.active] = self.origin[self.active] + self.scale*step
        q = self.points[self.tri]
        return (q[:, 1:] - q[:, :1])/self.scale

    def _energy(self, x):
        cfg = self.cfg
        arap = cfg["arap"]; safe = cfg["safe"]; growth_uv = cfg["growth_uv"]
        straighten = cfg["straighten"]; direction_weight = cfg["direction_weight"]
        inv = self.inv; weights = self.weights; tri = self.tri
        active = self.active; factor = self.factor; points = self.points
        jac = inv @ self._edges_at(x)
        a, b, c, d = jac.reshape(-1, 4).T
        det = a*d-b*c
        cof = np.stack((d,-c,-b,a), axis=1).reshape(jac.shape)
        diff = jac - (nearest_rotation(jac) if arap else np.eye(2))
        barrier = np.minimum(det-.55, 0)
        sq = np.sum(diff**2, axis=(1, 2))
        cost = weights @ (sq + self.area_weight*(det-1)**2) + 100*(barrier @ barrier)
        # Penalize concentrated shear even when the determinant stays near one.
        if arap:
            cost += .25*(sq @ sq)
        shape_weight = weights + .5*sq if arap else weights
        grad = shape_weight[:, None, None]*diff + (self.area_weight*weights*(det-1)+100*barrier)[:, None, None]*cof
        if safe:
            if not np.all(det > 0):
                return np.inf, np.zeros_like(x)
            cost += .5*np.sum(det-1-np.log(det))
            grad += .25*(1-1/det)[:, None, None]*cof
            if cfg["world_area"] is not None:
                log_ratio = np.log(det/self.target)
                cost += 100*(log_ratio @ log_ratio)
                grad += (100*log_ratio/det)[:, None, None]*cof
                if cfg["tail"] is not None:
                    bounds, pressure = cfg["tail"]
                    penalty, derivative = tail_penalty(log_ratio, bounds)
                    cost += pressure*penalty
                    grad += (pressure*derivative/det)[:, None, None]*cof
        if growth_uv is not None:
            down = self.down
            violation = np.maximum(np.sum(jac*down,axis=(1,2))+.01,0.)
            cost += 5000*(violation @ violation)
            grad += 5000*violation[:,None,None]*down
            if straighten:
                lateral = np.sum(jac[:,:,0]*down[:,:,1], axis=1)
                cost += straighten*(lateral @ lateral)
                grad[:,:,0] += straighten*lateral[:,None]*down[:,:,1]
        for plane in self.turn_planes:
            excess = np.maximum(np.sum(jac*plane, axis=(1,2)), 0.)
            cost += 500*(excess @ excess)
            grad += 500*excess[:,None,None]*plane
        if cfg["sigma_floor"]:
            penalty, derivative = sigma_penalty(jac,cfg["sigma_floor"]+.02)
            cost += 1000*penalty
            grad += 1000*derivative
        if self.cones is not None:
            penalty, derivative = cone_penalty(jac, self.cones)
            cost += direction_weight*penalty
            grad += direction_weight*derivative
        g = inv.transpose(0,2,1) @ grad
        total = np.zeros_like(points)
        np.add.at(total, tri[:, 1:], g)
        np.add.at(total, tri[:, 0], -g.sum(axis=1))
        direction = total[active]
        if factor is not None:
            direction = self.solve_triangular(factor, direction, lower=True, check_finite=False)
        return cost, 2*direction.ravel()

    def hard_cone_seed(self, minimize, x):
        cfg = self.cfg
        if not cfg["safe"] or not self.turn_planes:
            raise ValueError('cone requires safe steps and growth tangents')
        planes = np.stack(self.turn_planes)
        if cfg["growth_uv"] is not None:
            planes = np.concatenate((planes, self.down[None]))
        used = np.any(planes != 0, axis=(2,3))
        inv = self.inv; tri = self.tri; points = self.points
        factor = self.factor; active = self.active
        def margin(edges):
            return -np.einsum('pfij,fij->pf', planes, inv @ edges)[used]
        # Phase I only constructs an interior seed. No infeasible iterate is exported.
        def feasibility(z):
            jac = inv @ self._edges_at(z)
            a,b,c,d = jac.reshape(-1,4).T
            gap = np.minimum(a*d-b*c-.08, 0.)
            cross = np.maximum(np.einsum('pfij,fij->pf', planes,jac)+.005, 0.)*used
            grad = gap[:,None,None]*np.stack((d,-c,-b,a),axis=1).reshape(jac.shape)
            grad += np.einsum('pf,pfij->fij',cross,planes)
            g = inv.transpose(0,2,1) @ grad
            total = np.zeros_like(points)
            np.add.at(total,tri[:,1:],g)
            np.add.at(total,tri[:,0],-g.sum(axis=1))
            if factor is not None:
                total = self.solve_triangular(factor,total,lower=True,check_finite=False)
            return .5*(gap@gap+np.sum(cross**2)+1e-7*(z@z)),total.ravel()+1e-7*z
        if cfg["seed"] is None:
            x = minimize(feasibility,x,jac=True,method='L-BFGS-B',
                         options={'maxiter':600,'ftol':1e-13}).x
        e = self._edges_at(x)
        if not np.all(np.linalg.det(e)>0) or not np.all(margin(e)>0):
            raise ValueError('no interior seed')
        return x, margin


def local_weld(mesh, old, *legacy, params=None, **overrides):
    """Relax only a UV neighbourhood of welded corners using the input as rest shape.

    Optional configuration accepts a params mapping/keyword overrides; legacy
    positional arguments remain supported in their original order.
    """
    from scipy.optimize import minimize
    cfg = normalize_local_weld_params(params, **overrides)
    if len(legacy) > len(_LOCAL_WELD_LEGACY_KEYS):
        raise TypeError('local_weld() takes at most %d positional config arguments' % len(_LOCAL_WELD_LEGACY_KEYS))
    for key in _LOCAL_WELD_LEGACY_KEYS[:len(legacy)]:
        if key in overrides or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("local_weld() got multiple values for argument '%s'" % key)
    for key, value in zip(_LOCAL_WELD_LEGACY_KEYS, legacy):
        cfg[key] = value
    state = _LocalWeldState(mesh, old, cfg)
    if not state.active.any():
        return state.rest.copy()
    x = np.zeros(2*state.active.sum())
    margin = None
    if cfg["hard_cone"]:
        x, margin = state.hard_cone_seed(minimize, x)
    if cfg["safe"]:
        x = safe_relax(state._energy, state._edges_at, x, margin)
    else:
        x = minimize(state._energy, x, jac=True, method='L-BFGS-B',
                     options={'maxiter': 400 if cfg['arap'] else 350, 'maxcor': 6}).x
    state._energy(x)
    trial = state.points[state.mesh]
    trial[~state.active[state.mesh]] = state.rest[~state.active[state.mesh]]
    return trial
