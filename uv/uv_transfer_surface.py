# -*- coding: utf-8 -*-
"""uv_transfer_surface.py — 高模表面 → 低模角点的 OBJ 级 UV 迁移（面内 chart 一致版）。

既有 `uv_transfer.py` 要求目标面是源面的**精确子集**（顶点坐标键匹配），
`uv_swap_core.py` 只做**同拓扑**装回；Decimate 后低模拓扑已变，两者都不适用。
本模块走表面对应：低模面在高模表面找对应位置，按重心坐标插值高模角点 UV。

面内 chart 一致性（修复跨 chart 角点混用）：
  - 旧版逐顶点独立找最近三角，同一个低模面 3 个角点可能落在高模不同 chart，
    导致面内 UV 翻折、图集重叠；本版改为**逐面定 chart 种子**：
    面心最近高模三角所属 chart 即种子 chart，该面 3 个角点都只在种子 chart 内
    找最近三角投影，保证面内不跨 chart。
  - 种子 chart 与角点无约束最近三角所属 chart 不一致的面记 `cross_chart_faces`，
    即 3D 上确实骑在原缝两侧的面（跨缝面），比例如实上报，不调阈值掩盖。

边界处理：
  - 角点到高模表面距离 > `max_dist`（默认按包围盒对角比例）→ 标记 `uncovered`，
    UV 写 NaN，**不臆造** UV；下游测量据此剔除。
  - 本模块纯 numpy + trimesh + scipy，可在普通 python 下单测。

内部分层：
  - 几何/IO 基元：`read_obj_uv` / `write_transfer_obj` / `_barycentric` /
    `_closest_point_tri` / `_weld` / `_high_chart_root` / `_surface_islands`；
  - `resolve_island_policy`：纯策略归一化（检测/处置分离）；
  - `_SurfaceTransfer`：持有单次迁移状态（种子选择 → 逐面投影 → 跨岛证据 → drop 收口），
    `transfer_surface` 只做入参归一化；`summarize_transfer` 统一产出诊断摘要；
  - `weld_corner_uvs`：由 `_corner_buckets` → `_cluster_edge_connected`/`_cluster_greedy`
    → `_apply_clusters` 组成，共享角点咬合与保向回退分层。
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402


def read_obj_uv(path):
    """读 OBJ 为 (V, F, UV_corner)；UV_corner 形状 (nf, 3, 2)，0-based。

    多边形扇形三角化；缺 vt 的角点记 (-1, -1)。
    """
    V, VT, F, FT = [], [], [], []
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("v "):
                V.append([float(x) for x in line.split()[1:4]])
            elif line.startswith("vt "):
                VT.append([float(x) for x in line.split()[1:3]])
            elif line.startswith("f "):
                vs, ts = [], []
                for tok in line.split()[1:]:
                    q = tok.split("/")
                    v = int(q[0])
                    vs.append(v if v > 0 else len(V) + v + 1)
                    if len(q) > 1 and q[1]:
                        t = int(q[1])
                        ts.append(t if t > 0 else len(VT) + t + 1)
                    else:
                        ts.append(0)
                if len(vs) == 3:
                    F.append(vs)
                    FT.append(ts)
                elif len(vs) > 3:
                    for k in range(1, len(vs) - 1):
                        F.append([vs[0], vs[k], vs[k + 1]])
                        FT.append([ts[0], ts[k], ts[k + 1]])
    V = np.array(V, float)
    VT = np.array(VT, float)
    F = np.array(F, int) - 1
    FT = np.array(FT, int) - 1
    UV = np.zeros((len(F), 3, 2))
    for fi in range(len(F)):
        for ki in range(3):
            ti = FT[fi, ki]
            UV[fi, ki] = VT[ti] if ti >= 0 else np.nan
    return V, F, UV


def index_uv_corners(UVc):
    """角点 UV (nf,3,2) → (VT, FT)：去重 vt，FT 为每角点 vt 索引。"""
    seen, VT, FT = {}, [], []
    for fi in range(len(UVc)):
        row = []
        for ki in range(3):
            key = tuple(np.round(UVc[fi, ki], 6))
            if key not in seen:
                seen[key] = len(VT)
                VT.append(UVc[fi, ki])
            row.append(seen[key])
        FT.append(row)
    return np.array(VT, float), np.array(FT, int)


def write_transfer_obj(path, V, F, UVc):
    """Write the transfer OBJ without inventing coordinates for uncovered corners."""
    if not np.isfinite(UVc).all():
        raise ValueError("cannot export OBJ with unverified UV corners")
    VT, FT = index_uv_corners(UVc)
    _os.makedirs(_os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        for p in V:
            fh.write("v %.6f %.6f %.6f\n" % tuple(p))
        for p in VT:
            fh.write("vt %.6f %.6f\n" % (p[0], p[1]))
        for f, row in zip(F, FT):
            fh.write("f %s\n" % " ".join("%d/%d" % (a, b + 1) for a, b in zip(f + 1, row)))


def _barycentric(p, a, b, c):
    """p 在三角 abc 的重心坐标；退化返回 None。"""
    v0, v1, v2 = b - a, c - a, p - a
    d00 = v0 @ v0
    d01 = v0 @ v1
    d11 = v1 @ v1
    den = d00 * d11 - d01 * d01
    if abs(den) < 1e-20:
        return None
    l1 = (d11 * (v2 @ v0) - d01 * (v2 @ v1)) / den
    l2 = (d00 * (v2 @ v1) - d01 * (v2 @ v0)) / den
    w = 1.0 - l1 - l2
    return np.array([w, l1, l2])


def _closest_point_tri(p, a, b, c):
    """点到三角最近点（Ericson），返回 (closest, 距离, 重心)。退化返回 None。"""
    from core.si_geom import closest_on_tris

    # Clamping barycentrics does not give the Euclidean projection onto an edge.
    cp = closest_on_tris(p[None], a[None], b[None], c[None])[0, 0]
    bary = _barycentric(cp, a, b, c)
    if bary is None or not np.isfinite(bary).all():
        return None
    return cp, float(np.linalg.norm(p - cp)), bary


def _weld(V, F, decimals=6):
    """按 3D 位置焊接重复顶点；面序保持 1:1。"""
    keys = np.round(V, decimals)
    lookup = {}
    Vw, Fw = [], []
    for f in F:
        row = []
        for vi in f:
            k = tuple(keys[int(vi)])
            if k not in lookup:
                lookup[k] = len(Vw)
                Vw.append(V[int(vi)])
            row.append(lookup[k])
        Fw.append(row)
    return np.asarray(Vw, float), np.asarray(Fw, int)


def _high_chart_root(F, UV, atol=1e-6):
    """高模按 UV 连续性并 chart：共享边且两端角点 UV 相等则同 chart。

    返回 root[fi]（连通分量编号）。口径与 uv_peek 岛连通一致，边并查集复用
    `core.topo.face_components`。
    """
    n = len(F)
    pairs = []

    edge = {}
    for fi, f in enumerate(F):
        for k in range(3):
            a, b = int(f[k]), int(f[(k + 1) % 3])
            key = (min(a, b), max(a, b))
            edge.setdefault(key, []).append((fi, k))

    def corner_uv(fi, vert):
        for ki in range(3):
            if F[fi, ki] == vert:
                return UV[fi, ki]
        return None

    for holders in edge.values():
        if len(holders) != 2:
            continue
        (i, ki), (j, kj) = holders
        a, b = int(F[i, ki]), int(F[i, (ki + 1) % 3])
        ui_a, ui_b = corner_uv(i, a), corner_uv(i, b)
        uj_a, uj_b = corner_uv(j, a), corner_uv(j, b)
        same = (ui_a is not None and uj_a is not None and uj_b is not None
                and np.allclose(ui_a, uj_a, atol=atol)
                and np.allclose(ui_b, uj_b, atol=atol))
        if same:
            pairs.append((i, j))
    from core import topo as _topo
    labels, _ = _topo.face_components(n, pairs)
    return labels.astype(int)


def _coplanar_faces(V, F, i, j, diag, tol=1e-7):
    """两个三角是否共面同向（法线平行且平面偏移可忽略）。"""
    p = V[F[i]]; q = V[F[j]]
    n1 = np.cross(p[1] - p[0], p[2] - p[0]); n2 = np.cross(q[1] - q[0], q[2] - q[0])
    l1 = float(np.linalg.norm(n1)); l2 = float(np.linalg.norm(n2))
    if l1 <= 1e-18 or l2 <= 1e-18:
        return False
    n1 = n1 / l1; n2 = n2 / l2
    if float(np.dot(n1, n2)) < 1.0 - 1e-9:
        return False
    return abs(float(np.dot(n1, q[0] - p[0]))) <= tol * max(float(diag), 1.0)


def _surface_islands(Fw):
    """焊接后高模面按共享边分 3D 连通块（同一件衣服的相邻 chart 同岛；分离的三角/配件不同岛）。"""
    from core import topo as _topo
    edge = {}
    for fi, f in enumerate(Fw):
        for k in range(3):
            a, b = int(f[k]), int(f[(k + 1) % 3])
            edge.setdefault((min(a, b), max(a, b)), []).append(fi)
    pairs = [(hs[0], hs[1]) for hs in edge.values() if len(hs) == 2]
    labels, _ = _topo.face_components(len(Fw), pairs)
    return np.asarray(labels)


def resolve_island_policy(strict_island=False, island_precision=None,
                          island_action="auto"):
    """解析跨岛策略为 (action, precision)：检测与处置分离。

    action: "preserve" 只记录跨岛冲突，不丢角点；"drop" 把满足精度条件的冲突角点
    标 uncovered/NaN。"auto" 在 precision>0 或 strict_island 时为 "drop"，否则 preserve。
    显式 "drop" 且 precision=0 时按严格档 precision=1.0 处理。
    """
    precision = 0.0 if island_precision is None else float(island_precision)
    if not np.isfinite(precision) or precision < 0.0 or precision > 1.0:
        raise ValueError("island_precision must be within [0, 1], got %r" % (island_precision,))
    action = "auto" if island_action is None else str(island_action).strip().lower()
    if action not in ("auto", "preserve", "drop"):
        raise ValueError("island_action must be auto/preserve/drop, got %r" % (island_action,))
    if strict_island:
        action, precision = "drop", 1.0
    elif action == "auto":
        action = "drop" if precision > 0.0 else "preserve"
    elif action == "drop" and precision == 0.0:
        precision = 1.0
    return action, precision


def _tri_normals(V, F):
    """逐三角单位法线；退化面返回零向量。"""
    n = np.cross(V[F[:, 1]] - V[F[:, 0]], V[F[:, 2]] - V[F[:, 0]])
    ln = np.linalg.norm(n, axis=1, keepdims=True)
    return np.where(ln > 1e-18, n / np.maximum(ln, 1e-18), 0.0)


class _SurfaceTransfer:
    """单次表面迁移的工作状态：几何索引、逐面种子、角点投影与跨岛检测。

    设计上把「几何匹配 / 每面投影 / 冲突检测」封装在类内，`transfer_surface` 只做
    参数归一化与策略收口；`run()` 在全部面投影结束后才应用 drop 策略，确保检测结果
    与处置动作解耦。
    """

    def __init__(self, Vh, Fh, UVh, Vl, Fl, max_dist, bbox_diag,
                 normal_filter, candidate_k, chart_atol, precision):
        import trimesh
        from scipy.spatial import cKDTree

        self.Vh = Vh
        self.Fh = Fh
        self.UVh = UVh
        self.Vl = Vl
        self.Fl = Fl
        self.n_f = len(Fl)
        self.max_dist = max_dist
        self.bbox_diag = bbox_diag
        self.precision = precision
        mesh = trimesh.Trimesh(vertices=Vh, faces=Fh, process=False)
        self.query = trimesh.proximity.ProximityQuery(mesh)

        # 高模常按面复制顶点：先按 3D 位置焊接再并 chart（面序 1:1，UVh 仍按面索引）
        self.Vhw, self.Fhw = _weld(Vh, Fh)
        self.chart_root = _high_chart_root(self.Fhw, UVh, atol=float(chart_atol))
        self.surf_island = _surface_islands(self.Fhw)

        # 先用实际三角表面的最近点确定面级种子，质心只用于同向面的备选。
        # 保持面内 chart 一致；同 chart 的精确最近角点不必压回种子三角边缘。
        self.normal_filter = normal_filter
        if normal_filter:
            self.kd_all = cKDTree(Vh[Fh].mean(axis=1))
            self.K = int(candidate_k) if candidate_k is not None else 24
            self.n_h = _tri_normals(Vh, Fh)
            self.n_l = _tri_normals(Vl, Fl)

        self.closest0, self.dist0, self.tri0 = self.query.on_surface(Vl)

        self.low_uvc = np.full((self.n_f, 3, 2), np.nan)
        self.high_uvc = np.full((self.n_f, 3, 2), np.nan)
        self.uncovered = np.zeros((self.n_f, 3), bool)
        self.face_chart = np.full(self.n_f, -1, int)
        self.cross = np.zeros(self.n_f, bool)
        self.island_conflict = np.zeros((self.n_f, 3), bool)
        self.island_conflict_qualified = np.zeros((self.n_f, 3), bool)
        self.island_support = np.zeros(self.n_f, float)

        if self.n_f:
            self.cent_l = Vl[Fl].mean(axis=1)
            _, self.dist_cent, self.tri0_cent = self.query.on_surface(self.cent_l)

    def _select_seed(self, fi):
        """返回 (seed 三角, seed 距离)；法线不同向时在同向质心候选里重选。"""
        best_t, best_d = int(self.tri0_cent[fi]), float(self.dist_cent[fi])
        if self.normal_filter and float(np.dot(self.n_l[fi], self.n_h[best_t])) <= 0.0:
            cent = self.cent_l[fi]
            cand = np.atleast_1d(self.kd_all.query(cent, k=min(self.K, len(self.Fh)))[1])
            best_same_t, best_same_d = None, np.inf
            for t in cand:
                if float(np.dot(self.n_l[fi], self.n_h[t])) <= 0.0:
                    continue
                res = _closest_point_tri(cent, *self.Vh[self.Fh[t]])
                if res is not None and res[1] < best_same_d:
                    best_same_t, best_same_d = int(t), res[1]
            if best_same_t is not None:
                best_t, best_d = best_same_t, best_same_d
        return best_t, best_d

    def _project_face(self, fi, best_t, best_d):
        """把单个低模面的角点投影到种子 chart，并记录跨缝/跨岛证据。"""
        seed = int(self.chart_root[best_t])
        self.face_chart[fi] = seed
        if not np.isfinite(best_d) or best_d > self.max_dist:
            self.uncovered[fi, :] = True
            return
        Vh, Fh, UVh = self.Vh, self.Fh, self.UVh
        Vl, Fl = self.Vl, self.Fl
        chart_root, surf_island = self.chart_root, self.surf_island
        max_dist = self.max_dist
        # Nearby evidence in a different source chart remains a cross-seam warning
        # even when that corner cannot safely be interpolated in the chosen chart.
        vertices = Fl[fi]
        nearest_v = [int(self.tri0[v]) for v in vertices]
        seed_island = int(surf_island[best_t])
        support_count = sum(
            1 for v, near in zip(vertices, nearest_v)
            if float(self.dist0[v]) <= max_dist and int(surf_island[near]) == seed_island)
        self.island_support[fi] = support_count / 3.0
        self.cross[fi] = bool(np.any((self.dist0[vertices] <= max_dist)
                                     & (chart_root[self.tri0[vertices]] != seed)))
        for ki, v in enumerate(vertices):
            nearest = nearest_v[ki]
            t = best_t
            d_surf = float(self.dist0[v])
            res = _closest_point_tri(Vl[v], *Vh[Fh[best_t]])
            d_seed = res[1] if res is not None else np.inf
            bary = res[2] if res is not None else None
            if (res is not None and nearest != best_t and chart_root[nearest] == seed
                    and d_surf <= max_dist
                    and _coplanar_faces(Vh, Fh, best_t, nearest, self.bbox_diag)):
                t = nearest
                bary = _barycentric(self.closest0[v], *Vh[Fh[t]])
            conflict = bool(nearest != best_t and chart_root[nearest] != seed
                            and surf_island[nearest] != surf_island[best_t]
                            and (not np.isfinite(d_seed) or d_seed > max_dist))
            self.island_conflict[fi, ki] = conflict
            if (conflict and self.precision > 0.0
                    and self.island_support[fi] >= (1.0 - self.precision)):
                self.island_conflict_qualified[fi, ki] = True
            if bary is None or not np.isfinite(d_surf) or d_surf > max_dist:
                self.uncovered[fi, ki] = True
                continue
            mapped = bary @ UVh[t]
            if not np.isfinite(mapped).all():
                self.uncovered[fi, ki] = True
                continue
            self.high_uvc[fi, ki] = self.low_uvc[fi, ki] = mapped

    def run(self, action):
        """执行逐面投影，并在最后按 action 决定是否把 qualified 冲突丢空。"""
        for fi in range(self.n_f):
            best_t, best_d = self._select_seed(fi)
            self._project_face(fi, best_t, best_d)

        # 跨岛检测与处置分离：drop 策略才把 qualified 冲突角点退出投影与 weld。
        if action == "drop":
            drop = self.island_conflict_qualified & ~self.uncovered
            if drop.any():
                self.uncovered |= drop
                self.low_uvc[drop] = np.nan
                self.high_uvc[drop] = np.nan

        return dict(low_uvc=self.low_uvc, high_uvc=self.high_uvc,
                    uncovered=self.uncovered, face_chart=self.face_chart,
                    cross_chart_faces=self.cross,
                    island_conflict=self.island_conflict,
                    island_conflict_qualified=self.island_conflict_qualified,
                    island_action=action, island_precision=float(self.precision),
                    island_support=self.island_support,
                    chart_root=self.chart_root, dist=self.dist0, tri_id=self.tri0)


def transfer_surface(Vh, Fh, UVh, Vl, Fl, max_dist=None, bbox_diag=None,
                     normal_filter=True, candidate_k=None, chart_atol=1e-6,
                     strict_island=False, island_precision=None,
                     island_action="auto"):
    """把高模角点 UV 迁移到低模角点（面内 chart 一致）。

    参数
    ----
    Vh, Fh : 高模顶点 / 三角面（0-based）
    UVh    : (nf, 3, 2) 高模逐角点 UV
    Vl, Fl : 低模顶点 / 三角面
    max_dist : 面心及每角点到匹配表面的距离阈值；缺省取 bbox_diag 的 0.5%
    bbox_diag : 高模包围盒对角（缺省自算）
    normal_filter : True（默认）时在最近若干候选高模面里优先选与低模面几何法线
        同向（dot > 0）的面，避免薄片/双层衣物上选中背面种子导致 UV 镜像翻转；
        无同向候选时退回最近距离。
    candidate_k : 法线不匹配时搜索同向面的质心 KDTree 候选数（缺省 24）。
    chart_atol : 高模 chart 合并的 UV 容差（默认 1e-6）。
    island_precision : 跨 3D 分离岛的连续精度旋钮 [0, 1]。对每个面计算
        「角点最近表面位于 seed 3D 岛的占比」support；当 support >= 1 - precision 时，
        跨另一 3D 岛且到 seed 三角距离 > max_dist 的角点进入 island_conflict_qualified。
    island_action : 跨岛检测的处置策略："auto"（默认：precision>0 或 strict 时 drop，
        否则 preserve）/ "preserve"（只记录 island_conflict，保留投影不丢角点）/
        "drop"（把 qualified 冲突角点标 uncovered 并写 NaN）。
    strict_island : 兼容旧调用；True 等价 island_action="drop" + island_precision=1.0。

    返回
    ----
    dict(low_uvc (nf,3,2) 低模角点 UV, high_uvc (nf,3,2) 种子 chart 插值 UV,
         uncovered (nf,3) bool, face_chart (nf,) 种子 chart,
         cross_chart_faces (nf,) 无约束最近 chart 与种子不一致的跨缝面,
         island_conflict (nf,3) bool 原始跨岛冲突,
         island_conflict_qualified (nf,3) bool 按 precision/support 命中过滤条件的冲突,
         island_action str 实际处置, island_precision float 实际精度,
         island_support (nf,) 每面 seed 3D 岛支持占比, dist (nl,), tri_id (nl,))
    """
    Vh = np.asarray(Vh, float)
    Fh = np.asarray(Fh, int)
    UVh = np.asarray(UVh, float)
    Vl = np.asarray(Vl, float)
    Fl = np.asarray(Fl, int)
    action, precision = resolve_island_policy(
        strict_island=strict_island, island_precision=island_precision,
        island_action=island_action)
    if bbox_diag is None:
        bbox_diag = float(np.linalg.norm(np.ptp(Vh, axis=0))) if len(Vh) else 1.0
    if max_dist is None:
        max_dist = 0.005 * bbox_diag
    state = _SurfaceTransfer(Vh, Fh, UVh, Vl, Fl, max_dist, bbox_diag,
                             normal_filter, candidate_k, chart_atol, precision)
    return state.run(action)


def summarize_transfer(tr):
    """把 transfer_surface 结果收成可 JSON 序列化的迁移诊断摘要。"""
    return dict(
        cross_chart_faces=int(np.sum(tr["cross_chart_faces"])),
        uncovered_corners=int(np.sum(tr["uncovered"])),
        island_conflict_corners=int(np.sum(
            np.asarray(tr.get("island_conflict", np.zeros((0, 3))), bool))),
        island_conflict_qualified_corners=int(np.sum(
            np.asarray(tr.get("island_conflict_qualified", np.zeros((0, 3))), bool))),
        islands_fully_supported=int(np.sum(
            np.asarray(tr.get("island_support", []), float) >= 1.0 - 1e-12)),
        faces=int(len(tr["low_uvc"])))


def _signed_area(uv_rows):
    a = uv_rows[:, 1] - uv_rows[:, 0]
    b = uv_rows[:, 2] - uv_rows[:, 0]
    return 0.5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])


def _corner_buckets(Fl, face_chart, UVc, uncovered, areas, area_weight):
    """按 (低模顶点, 种子 chart) 收集有效角点：(fi, ki, uv, weight)。"""
    buckets = {}
    for fi in range(len(Fl)):
        ch = int(face_chart[fi])
        if ch < 0:
            continue
        w = float(areas[fi]) if area_weight else 1.0
        for ki in range(3):
            if uncovered is not None and bool(uncovered[fi, ki]):
                continue
            uv = UVc[fi, ki]
            if not np.all(np.isfinite(uv)):
                continue
            key = (int(Fl[fi, ki]), ch)
            buckets.setdefault(key, []).append((fi, ki, uv.astype(float), w))
    return buckets


def _cluster_edge_connected(Fl, buckets, face_chart, tol):
    """沿共享低模边 + 同 chart + 边两端 UV 差 ≤ tol 做并查集聚类。"""
    clusters_out = []
    parent = {}
    members = {}
    anchor = {}
    anchor_key = {}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def add(x, uv, w):
        if x not in parent:
            parent[x] = x
            members[x] = []
            anchor[x] = uv
            anchor_key[x] = x
        members[x].append((x, uv, w))

    node_uv = {}
    node_w = {}
    for entries in buckets.values():
        for fi, ki, uv, w in entries:
            x = (fi, ki)
            node_uv[x] = uv; node_w[x] = w
            add(x, uv, w)

    edge_holders = {}
    for fi in range(len(Fl)):
        for ki in range(3):
            a = int(Fl[fi, ki]); b = int(Fl[fi, (ki + 1) % 3])
            ka, kb = (fi, ki), (fi, (ki + 1) % 3)
            if ka not in node_uv or kb not in node_uv:
                continue
            key = (a, b) if a < b else (b, a)
            edge_holders.setdefault(key, []).append((fi, ka, kb, a, b))

    def try_union(x, y):
        rx, ry = find(x), find(y)
        if rx == ry:
            return
        # 选择先出现的锚点（按角点节点下标）保证确定性
        if anchor_key[ry] < anchor_key[rx]:
            rx, ry = ry, rx
        ax = anchor[rx]
        for _node, uv, _w in members[ry]:
            if tol is not None and float(np.linalg.norm(uv - ax)) > tol + 1e-15:
                return
        parent[ry] = rx
        members[rx].extend(members[ry])
        members[ry] = []

    for holders in edge_holders.values():
        if len(holders) < 2:
            continue
        for i in range(len(holders)):
            fi, ka, kb, a, b = holders[i]
            for j in range(i + 1, len(holders)):
                fj, kja, sjb, aj, bj = holders[j]
                if int(face_chart[fi]) != int(face_chart[fj]) or fi == fj:
                    continue
                # 对齐端点（统一按顶点 a/b 比较）
                xa, xb = (ka, kb) if a == aj and b == bj else (kb, ka)
                if tol is not None:
                    if float(np.linalg.norm(node_uv[xa] - node_uv[kja])) > tol + 1e-15:
                        continue
                    if float(np.linalg.norm(node_uv[xb] - node_uv[sjb])) > tol + 1e-15:
                        continue
                try_union(xa, kja)
                try_union(xb, sjb)

    comps = {}
    for x in parent:
        if not members[find(x)]:
            continue
        comps.setdefault(find(x), []).append(x)
    for root, nodes in comps.items():
        entries = []
        for x in nodes:
            entries.append((x[0], x[1], node_uv[x], node_w[x]))
        entries.sort(key=lambda e: (e[0], e[1]))
        clusters_out.append(entries)
    return clusters_out


def _cluster_greedy(buckets, tol):
    """每个角点只并入「锚点距离 ≤ tol」的最近簇；tol=None 时组内全合并。"""
    clusters_out = []
    for entries in buckets.values():
        if tol is None:
            clusters_out.append(entries)
            continue
        local = []  # (anchor, [entries])
        for e in entries:
            uv = e[2]
            best = None
            best_d = tol + 1e-15
            for ci, (anc, mem) in enumerate(local):
                d = float(np.linalg.norm(uv - anc))
                if d <= best_d:
                    best_d = d
                    best = ci
            if best is None:
                local.append((uv, [e]))
            else:
                local[best][1].append(e)
        clusters_out.extend(mem for _, mem in local)
    return clusters_out


def _apply_clusters(UVc, clusters_out, preserve_orientation, orientation_fallback):
    """把每个簇合并为面积加权均值；保向模式下拒绝/回退会制造翻面的合并。"""
    cur = np.array(UVc, float, copy=True)
    rejected = 0
    fallback = 0
    prepared = []
    for members_list in clusters_out:
        wsum = sum(e[3] for e in members_list)
        merged = sum(e[2] * e[3] for e in members_list) / wsum
        prepared.append((wsum, merged, members_list))
    if preserve_orientation:
        prepared.sort(key=lambda z: (-z[0], z[2][0][0], z[2][0][1]))

    for wsum, merged, members_list in prepared:
        if preserve_orientation:
            aff = sorted({e[0] for e in members_list})
            before = _signed_area(cur[aff])
            # 候选：加权均值优先；若均值导致新翻面，回退到簇内成员原 UV（按面积权重降序）
            targets = [merged]
            if orientation_fallback:
                for _fi, _ki, uv, _w in sorted(members_list, key=lambda e: -e[3]):
                    if not any(np.allclose(uv, t, atol=1e-12) for t in targets):
                        targets.append(uv)
            applied = False
            for ti, target in enumerate(targets):
                cand = cur.copy()
                for fi, ki, _uv, _w in members_list:
                    cand[fi, ki] = target
                after = _signed_area(cand[aff])
                violate = bool(((before > 1e-12) & (after <= 1e-12)).any())
                if not violate:
                    cur = cand
                    applied = True
                    if ti > 0:
                        fallback += 1
                    break
            if not applied:
                rejected += 1
        else:
            for fi, ki, _uv, _w in members_list:
                cur[fi, ki] = merged
    return cur, rejected, fallback


def weld_corner_uvs(Vl, Fl, UVc, face_chart, uncovered=None, area_weight=True,
                    cluster_tol=0.1, edge_connected=False, preserve_orientation=False,
                    orientation_fallback=True):
    """共享角点 UV 咬合：同一低模顶点 + 同一高模种子 chart 的角点合并为一个 UV。

    R2 面级对应逐面独立投影后，相邻低模面即使落在同一高模 chart 内，共享顶点
    的角点 UV 仍可能来自不同高模三角而不相等 → 低模 chart 碎片化、覆盖压缩。
    本函数以 (低模顶点, 种子 chart) 为组，对组内有效角点做面积加权平均并回写，
    使同 chart 内共享角点连续；不同种子 chart 之间保持分离（保住源缝）。

    cluster_tol（默认 0.1 UV；None = 组内全合并，兼容旧行为）：
      非 None 时做 UV 距离贪心聚类——每个角点只并入「锚点距离 ≤ cluster_tol」的
      最近簇，避免同一顶点因错配/跨缝出现相距半张图集的 UV 被强行平均。
    edge_connected=True：只允许沿共享低模边（且该边两端 UV 差均 ≤ cluster_tol）
      传播合并，禁止仅共享顶点的角点跨缝合并；簇内仍限制到锚点距离 ≤ cluster_tol。
    preserve_orientation=True：按簇面积权重从大到小尝试应用合并；若加权均值会让任一
      原本非负 UV 面积的面变成 ≤0（折叠/翻面），orientation_fallback=True 时依次回退
      到簇内成员原 UV（按面积权重降序）作为合并目标，仍不行则拒绝该簇。回退成功的簇
      计入 fallback_clusters，被拒簇计入 rejected_clusters。

    返回 dict(uv (nf,3,2), groups, clusters, rejected_clusters,
              changed_corners, max_uv_shift)。
    """
    UVc = np.asarray(UVc, float)
    Fl = np.asarray(Fl, int)
    out = np.array(UVc, float, copy=True)
    n_f = len(Fl)
    if n_f == 0:
        return dict(uv=out, groups=0, clusters=0, rejected_clusters=0,
                    fallback_clusters=0, changed_corners=0, max_uv_shift=0.0)

    tri = np.asarray(Vl, float)[Fl]
    areas = 0.5 * np.linalg.norm(
        np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1)
    areas = np.maximum(areas, 1e-18)

    buckets = _corner_buckets(Fl, face_chart, UVc, uncovered, areas, area_weight)
    tol = None if cluster_tol is None else float(cluster_tol)
    if edge_connected:
        clusters_out = _cluster_edge_connected(Fl, buckets, face_chart, tol)
    else:
        clusters_out = _cluster_greedy(buckets, tol)
    cur, rejected, fallback = _apply_clusters(
        UVc, clusters_out, preserve_orientation, orientation_fallback)

    changed = 0
    max_shift = 0.0
    for fi in range(n_f):
        for ki in range(3):
            d = float(np.linalg.norm(cur[fi, ki] - UVc[fi, ki]))
            if np.isfinite(d) and d > 1e-12:
                changed += 1
                max_shift = max(max_shift, d)
    return dict(uv=cur, groups=len(buckets), clusters=len(clusters_out),
                rejected_clusters=rejected, fallback_clusters=fallback,
                changed_corners=changed, max_uv_shift=max_shift)
