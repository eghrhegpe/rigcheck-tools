# -*- coding: utf-8 -*-
"""uv_weld_local.py — 局部 UV 求解状态机与 solve_local_uv 入口。"""
import math
import numpy as np
from core import uv_params as _uv_params
from tools.uv.uv_weld_topology import _REQUIRED, _pairs_vt
from tools.uv.uv_weld_metrics import _triangles


_SOLVE_LOCAL_UV_DEFAULTS = {
    "seam_pairs": _REQUIRED, "seam_strength": _REQUIRED,
    "preserve": 1.0, "arap_weight": 1.0, "iterations": 8,
    "seam_target": None,
}


_SOLVE_LOCAL_UV_LEGACY_KEYS = (
    "seam_pairs", "seam_strength", "preserve", "arap_weight",
    "iterations", "seam_target",
)


normalize_solve_local_uv_params = _uv_params.make_param_normalizer(
    _SOLVE_LOCAL_UV_DEFAULTS, "solve_local_uv")


class _LocalUvState:
    def __init__(self, mesh, cfg):
        initial, rest_uv, F, FT, movable = mesh
        self.cfg = cfg
        self.F, self.FT = F, FT
        self.uv = np.asarray(initial, float).copy()
        self.fixed_uv = self.uv.copy()  # frozen 节点坐标常量（用于消元进 RHS）
        self.rest_uv = np.asarray(rest_uv, float)
        n_vt = len(self.uv)
        self.movable = sorted(set(int(v) for v in movable if 0 <= int(v) < n_vt))
        self.mov_pos = {v: i for i, v in enumerate(self.movable)}
        self.m = len(self.movable)

    def _prepare(self):
        self.tris = _triangles(self.F, self.FT)
        self.pairs = _pairs_vt(self.cfg["seam_pairs"])
        try:
            from scipy import sparse
            from scipy.sparse.linalg import spsolve
        except Exception:  # pragma: no cover - scipy 是本仓库既有依赖
            raise
        self.sparse, self.spsolve = sparse, spsolve
        # 邻接矩阵权重累计（每条无向边在面边中可能出现一次；不相邻面边共享只按边出现次数）
        self.edge_terms = []
        if self.cfg["arap_weight"] > 0.0:
            for tri in self.tris:
                a, b, c = tri
                for i, j in ((a, b), (b, c), (c, a)):
                    if i == j:
                        continue
                    self.edge_terms.append((i, j, tri))

    def _local_rotations(self):
        rot = {}
        uv, rest_uv = self.uv, self.rest_uv
        for tri in self.tris:
            a, b, c = tri
            # 三边中点中心化更稳健；2D 旋转角度 atan2(Σ cross, Σ dot)
            cross = dot = 0.0
            for i, j in ((a, b), (b, c), (c, a)):
                x = rest_uv[j] - rest_uv[i]
                y = uv[j] - uv[i]
                cross += x[0] * y[1] - x[1] * y[0]
                dot += x[0] * y[0] + x[1] * y[1]
            ang = math.atan2(cross, dot)
            cs, sn = math.cos(ang), math.sin(ang)
            rot[tri] = np.array([[cs, -sn], [sn, cs]], float)
        return rot

    def _build_system(self, rot):
        m = self.m
        mov_pos = self.mov_pos
        uv, rest_uv, fixed_uv = self.uv, self.rest_uv, self.fixed_uv
        rows, cols, data = [], [], []
        rhs = np.zeros((m, 2), float)

        def add_quad(i, j, w):
            """给能量 w*||u_i - u_j||^2 加刚度（只对自由度变量）。"""
            ii, jj = mov_pos.get(i), mov_pos.get(j)
            if ii is not None:
                rows.append(ii); cols.append(ii); data.append(data_w[0])
            if jj is not None:
                rows.append(jj); cols.append(jj); data.append(data_w[0])
            if ii is not None and jj is not None:
                rows.append(ii); cols.append(jj); data.append(-data_w[0])
                rows.append(jj); cols.append(ii); data.append(-data_w[0])

        data_w = [0.0]
        arap_weight = self.cfg["arap_weight"]
        preserve = self.cfg["preserve"]
        if arap_weight > 0.0:
            # ARAP 边项：|| (u_i - u_j) - R_t (x_i - x_j) ||^2，i<j 只加一次
            seen_edge = set()
            for i, j, tri in self.edge_terms:
                key = (i, j) if i < j else (j, i)
                if key in seen_edge:
                    continue
                seen_edge.add(key)
                data_w[0] = float(arap_weight)
                add_quad(i, j, arap_weight)
                r = rot[tri] @ (rest_uv[j] - rest_uv[i])
                # 线性项：-2 r·(u_i-u_j) → 方程中 +(-r) 到 rhs_i，+r 到 rhs_j
                ii, jj = mov_pos.get(i), mov_pos.get(j)
                if ii is not None:
                    rhs[ii] -= r
                    if jj is None:
                        rhs[ii] += fixed_uv[j]  # 冻结邻点消元：+u_j
                if jj is not None:
                    rhs[jj] += r
                    if ii is None:
                        rhs[jj] += fixed_uv[i]  # 冻结邻点消元：+u_i
        # preserve 项
        if preserve > 0.0:
            for v in self.movable:
                i = mov_pos[v]
                rows.append(i); cols.append(i); data.append(float(preserve))
                rhs[i] += float(preserve) * rest_uv[v]
        # seam 弹簧项；strength 为当前 continuation 强度
        seam_strength = self.cfg["seam_strength"]
        seam_target = self.cfg["seam_target"]
        for pi, (a, b) in enumerate(self.pairs):
            w = float(seam_strength)
            if w <= 0.0:
                continue
            if seam_target is not None:
                tgt = np.asarray(seam_target[pi], float)  # (x_a, x_b)
                # 能量 w * ( (u_a - u_b) - (tgt_a - tgt_b) )²
                # 简化：以目标差 d = tgt_a - tgt_b 作为期望 u_a-u_b
                d = tgt[0] - tgt[1]
            else:
                d = np.zeros(2)
            # 用弹簧力 w*(u_a - u_b - d)
            data_w[0] = w
            add_quad(a, b, w)
            ia, ib = mov_pos.get(a), mov_pos.get(b)
            # 期望 u_a-u_b=d => 方程中 a 行 -w*d, b 行 +w*d
            if ia is not None:
                rhs[ia] += w * d
                if ib is None:
                    rhs[ia] += w * fixed_uv[b]  # u_a = u_b_frozen + d
            if ib is not None:
                rhs[ib] -= w * d
                if ia is None:
                    rhs[ib] += w * fixed_uv[a]  # u_b = u_a_frozen - d
        A = self.sparse.coo_matrix((data, (rows, cols)), shape=(m, m)).tocsr()
        return A, rhs

    def run(self):
        if self.m == 0:
            return self.uv
        self._prepare()
        sparse = self.sparse
        for _it in range(max(1, int(self.cfg["iterations"]))):
            rot = self._local_rotations()
            A, rhs = self._build_system(rot)
            # 极小对角正则，避免无锚点平移零空间奇异
            A = A + sparse.eye(self.m, format="csr") * 1e-10
            X = self.spsolve(A, rhs)
            if X.ndim == 1:
                X = X.reshape(self.m, 2)
            uv_new = self.uv.copy()
            uv_new[self.movable] = X
            delta = float(np.max(np.abs(uv_new - self.uv)))
            self.uv = uv_new
            if delta < 1e-10:
                break
        return self.uv


def solve_local_uv(initial, rest_uv, F, FT, movable, *legacy, **options):
    """在 movable 节点上求解 ARAP + seam 弹簧 + preserve（frozen 节点保持 initial）。

    seam_pairs: [(vt_a, vt_b), ...]；接缝目标为两侧相等（seam_target=None），或给定
    {pair_index: (xa, xb)} 目标位置（用于保持/进一步拉近）。
    返回新的 VT 副本。可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    cfg = _uv_params.bind_legacy_options(
        normalize_solve_local_uv_params, _SOLVE_LOCAL_UV_LEGACY_KEYS,
        legacy, options, "solve_local_uv")
    if cfg["seam_pairs"] is _REQUIRED:
        raise TypeError("solve_local_uv() missing required argument: 'seam_pairs'")
    if cfg["seam_strength"] is _REQUIRED:
        raise TypeError("solve_local_uv() missing required argument: 'seam_strength'")
    state = _LocalUvState((initial, rest_uv, F, FT, movable), cfg)
    return state.run()
