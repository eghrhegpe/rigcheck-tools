# -*- coding: utf-8 -*-
"""uv_legalize.py — 可跨资产复用的 UV 生成/合法化原语（精确审计驱动，不绑主线资产）。

流程（零 UV 白模先在 G2 网页 UV 产出候选图集后使用）：
  partition_chart_legal  : 对精确审计不通过的 chart，按 UV/3D 邻接贪心合并面，只在联合体精确合法时合并；
                           把非法 chart 拆成若干合法子 chart（保留原 UV 坐标，不改形状）。
  partition_chart_spatial: 对大型非法 chart 按 3D 面心 PCA 主轴中位递归二分，直到每片精确合法（O(N log N) 级切分）。
  repair_illegal_charts  : 整图预修复：合法 chart 保留，中等 chart 邻接贪心合并拆片、大 chart 空间递归拆分，
                           单面负面积/退化用正面积 UV 修复，并给每个 chart 分配独立 VT id；供 pipeline 自动调用。
  align_vertices_by_vt   : 按 (3D 顶点, VT id) 展开为 V/VT 等长网格，满足 xatlas add_mesh(uvs=) 输入约束。
  split_charts_to_seams  : 按子 chart 复制 V/VT 缝点，写出可直接进 xatlas/Blender 重排料的三角网格。
  xatlas_pack_existing   : 用 xatlas 原生 packer 重排已有 UV（add_mesh + use_input_mesh_uvs），不重展。
  canonicalize_whole_negative_charts : xatlas 会镜像部分 chart，按 bbox 反射回正朝向（面积/形状不变）。
  relocate_cross_uv_overlaps : 对残余跨 chart 微小重叠，优先平移小 chart 到空闲区（面积不变），放不下才收缩。
  resolve_cross_uv_overlaps : 兼容入口：对残余跨 chart 微小重叠做去重后的最小缩放搜索。
  fill_zero_uv_faces     : 把超小/零 UV 面（xatlas 可能丢弃）作为微三角放进预留条带，保证面数不丢。
  fill_zero_uv_faces_free : 优先把零 UV 微面放进既有图集空闲位置，不缩放既有图集。
  whole_atlas_audit      : 逐 chart 精确审计聚合 + 全图精确重叠（跨 chart 也计入）。
  legalize_atlas_pipeline: 端到端编排：拆非法 chart → 拆缝 → xatlas 原生重排料 → 整岛回正 →
                           碰撞无损平移/回退缩放 → 缺面补位 → 全图精确验收（不绑资产路径）。
所有判定复用 uv_injectivity；精确 2D 重叠是最终合法性判据，栅格仅诊断。
"""
import math
import collections
import time
from collections.abc import Mapping
import numpy as np

from core.mesh_io import ObjAttributes, ObjFaceState, ObjMetadata, align_obj_attributes, load_obj_vtn
from core import uv_injectivity as inj
from tools.uv import uv_params as _uv_params
from core import uv_geom as _geom


# 兼容入口：严格合法判定单源在 uv_injectivity（与 audit_faces 字段同层维护）。
exact_legal = inj.exact_legal


def _chart_signed_uv_area(VT, F, FT, faces):
    sa = 0.0
    for fi in faces:
        f = [int(x) for x in F[int(fi)]]
        ft = [int(x) for x in FT[int(fi)]]
        uv = VT[ft]
        for k in range(1, len(f) - 1):
            sa += ((uv[k, 0] - uv[0, 0]) * (uv[k + 1, 1] - uv[0, 1])
                   - (uv[k, 1] - uv[0, 1]) * (uv[k + 1, 0] - uv[0, 0]))
    return 0.5 * sa


def mirror_chart_uv(VT, F, FT, faces, axis=0):
    """在 chart 自身 bbox 内反射 U 或 V（不移动 bbox，不改面积/周长）。返回新 VT（不修改输入）。"""
    VT2 = np.array(VT, float, copy=True)
    tids = sorted({int(t) for fi in faces for t in FT[int(fi)]})
    if not tids:
        return VT2
    pts = VT2[tids]
    lo, hi = float(pts[:, axis].min()), float(pts[:, axis].max())
    VT2[tids, axis] = lo + hi - VT2[tids, axis]
    return VT2


def partition_chart_legal(V, VT, F, FT, faces, zero_tol=1e-12, area_tol=1e-12, eps=1e-12):
    """把单个非法 chart 的面拆成若干精确合法子 chart（返回面列表的列表）。

    只沿共享 3D 边（优先，长边先）或共享 3D 顶点邻接合并；候选联合体必须通过
    uv_injectivity.audit_faces 全项（canonical/raw/deg/overlap/mirror）。每个面单独起组，
    因而单面若本身合法（无非零 UV 退化/负面积）一定可保留。degenerate 单面不应传进来。
    """
    faces = [int(x) for x in faces]
    if len(faces) <= 1:
        return [faces]
    edge_map = collections.defaultdict(list)
    vert_map = collections.defaultdict(list)
    for fi in faces:
        f = [int(v) for v in F[fi]]
        for v in set(f):
            vert_map[v].append(fi)
        for k in range(len(f)):
            a, b = f[k], f[(k + 1) % len(f)]
            edge_map[(a, b) if a < b else (b, a)].append(fi)
    pairs = {}
    for e, fs in edge_map.items():
        if len(fs) == 2:
            fa, fb = fs
            L = float(np.linalg.norm(V[e[0]] - V[e[1]])) if V is not None else 0.0
            pairs[(min(fa, fb), max(fa, fb))] = L + 1e6
    for v, fs in vert_map.items():
        for i in range(len(fs)):
            for j in range(i + 1, len(fs)):
                key = (min(fs[i], fs[j]), max(fs[i], fs[j]))
                if key not in pairs:
                    pairs[key] = 1.0
    order = sorted(pairs.items(), key=lambda kv: (-kv[1], kv[0]))
    from core.mesh_topo import lazy_union_find  # 统一并查集实现源
    find, union, _count = lazy_union_find()
    members = {}
    for fi in faces:
        find(fi); members[fi] = [fi]
    for (fa, fb), _w in order:
        ra, rb = find(fa), find(fb)
        if ra == rb:
            continue
        cand = members[ra] + members[rb]
        r = inj.audit_faces(V, VT, F, FT, cand, zero_tol=zero_tol, area_tol=area_tol, eps=eps, include_pairs=False)
        if exact_legal(r):
            merged = members.pop(ra) + members.pop(rb)
            union(ra, rb)
            members[find(ra)] = merged
    return sorted([sorted(v) for v in members.values()])


def _signed_uv_area_pts(pts):
    """扇形三角化多边形 UV 点的 signed 面积（仅用于单面修复辅助）。"""
    a = 0.0
    for k in range(1, len(pts) - 1):
        a += float(_geom.tri_area2(pts[0, 0], pts[0, 1], pts[k, 0], pts[k, 1],
                                   pts[k + 1, 0], pts[k + 1, 1]))
    return 0.5 * a


def make_positive_face_uv(uv, target_area=None, area_tol=1e-16):
    """把单个非法面的 UV 修成正面积（保持不影响其他面）：负面积在其 bbox 内镜像，退化则按 target_area 生成直角三角形。

    area_tol：与 audit_faces 的退化阈值一致；|signed area| <= area_tol 的正面积微三角也按退化重建，
    避免出现“正面积但审计仍判 degenerate_triangles”的漏修。
    """
    pts = np.asarray(uv, float).copy()
    s = _signed_uv_area_pts(pts)
    tol = max(1e-16, float(area_tol))
    if abs(s) > tol:
        if s < 0:
            lo, hi = float(pts[:, 0].min()), float(pts[:, 0].max())
            if hi - lo > 1e-12:
                pts[:, 0] = lo + hi - pts[:, 0]
            else:
                lo, hi = float(pts[:, 1].min()), float(pts[:, 1].max())
                if hi - lo > 1e-12:
                    pts[:, 1] = lo + hi - pts[:, 1]
            if _signed_uv_area_pts(pts) > 0:
                return pts
        else:
            return pts
    c = pts.mean(0)
    ta = float(target_area) if target_area and target_area > 0 else 1e-8
    L = max(1e-5, (2.0 * max(ta, tol * 2.0)) ** 0.5)
    return np.array([[c[0] - L / 2, c[1] - L / 2],
                     [c[0] + L / 2, c[1] - L / 2],
                     [c[0] - L / 2, c[1] + L / 2]], float)


_NUDGE_DEFAULTS = {
    "area_tol": 1e-12, "target_mult": 4.0, "safety": 1.3,
    "include_pairs": True, "max_rounds": 2, "search_dirs": 8,
    "margin_mult": 1.0,
}
_NUDGE_LEGACY_KEYS = (
    "area_tol", "target_mult", "safety", "include_pairs",
    "max_rounds", "search_dirs", "margin_mult",
)
normalize_nudge_degenerate_params = _uv_params.make_param_normalizer(
    _NUDGE_DEFAULTS, "nudge_degenerate_faces")


class _NudgeState:
    def __init__(self, mesh, cfg):
        V, VT, F, FT, faces = mesh
        self.cfg = cfg
        self.V = None if V is None else np.asarray(V, float)
        self.VT2 = np.array(VT, float, copy=True)
        self.F = F
        self.FT = FT
        self.faces = [int(fi) for fi in faces]
        for fi in self.faces:
            if len(FT[fi]) != 3:
                raise ValueError("nudge_degenerate_faces 只接受三角面（面 %d 有 %d 个角点）；多边形面先按三角扇拆分"
                                 % (fi, len(FT[fi])))
        self.thresh = float(cfg["margin_mult"]) * float(cfg["area_tol"])
        self.target = (max(float(cfg["target_mult"]), float(cfg["margin_mult"]) * 1.3)
                       * float(cfg["area_tol"]) * float(cfg["safety"]))
        self.moved = []

    def a2_of(self, fi, arr):
        q = arr[[int(t) for t in self.FT[fi]]]
        return float((q[1, 0] - q[0, 0]) * (q[2, 1] - q[0, 1])
                     - (q[1, 1] - q[0, 1]) * (q[2, 0] - q[0, 0]))

    @staticmethod
    def _defects(r):
        return int(r['degenerate_triangles'] + r['flipped_faces'] + r['canonical_flipped_faces']
                   + r['canonical_mixed_sign_faces'])

    def _audit(self):
        cfg = self.cfg
        return inj.audit_faces(self.V, self.VT2, self.F, self.FT, self.faces,
                               area_tol=cfg["area_tol"], include_pairs=cfg["include_pairs"])

    def _accepted(self, r, r0):
        return exact_legal(r) or (self._defects(r) < self._defects(r0) and r['overlap_pairs'] == 0)

    def _move_record(self, fi, t_k, before, area2_after):
        old, cur = before
        return dict(face=int(fi), vertex=int(t_k),
                    displacement=float(np.linalg.norm(self.VT2[t_k] - old)),
                    area2_before=float(cur), area2_after=float(area2_after))

    def _try_vertex(self, fi, k, cur, r0):
        ft = [int(t) for t in self.FT[fi]]
        t_k = ft[k]
        i1, i2 = ft[(k + 1) % 3], ft[(k + 2) % 3]
        p1, p2 = self.VT2[i1], self.VT2[i2]
        e = p2 - p1
        L = float(np.linalg.norm(e))
        if L <= 0.0:
            return None
        h_now = abs(cur) / L
        need = self.target / L - h_now
        if need <= 0.0:
            return None
        n = np.array([-e[1], e[0]], float) / L
        sign = 1.0 if cur >= 0.0 else -1.0
        if float(np.dot(self.VT2[t_k] - 0.5 * (p1 + p2), n)) * sign < 0.0:
            sign = -sign
        old = self.VT2[t_k].copy()
        self.VT2[t_k] = old + n * sign * need
        new_a2 = self.a2_of(fi, self.VT2)
        ok = abs(new_a2) > self.thresh
        if ok:
            r = self._audit()
            # 多缺陷 chart：单步修好一个面仍不整体合法，只要缺陷数严格下降且没引入重叠就接受，
            # 否则这些 chart 会“每步都被整体审计挡回、一步也走不动”。
            ok = self._accepted(r, r0)
        if ok:
            return self._move_record(fi, t_k, (old, cur), new_a2)
        self.VT2[t_k] = old
        # 解析方向被邻面挡住时，绕该顶点做有限方向搜索（确定性 8 方向 × 3 半径）
        for ang in range(int(self.cfg["search_dirs"])):
            th = 2.0 * math.pi * ang / float(self.cfg["search_dirs"])
            for mult in (1.5, 3.0, 6.0):
                d = np.array([math.cos(th), math.sin(th)], float)
                self.VT2[t_k] = old + d * (need * mult)
                cand = self.a2_of(fi, self.VT2)
                if abs(cand) <= self.thresh:
                    continue
                r2 = self._audit()
                if self._accepted(r2, r0):
                    rec = self._move_record(fi, t_k, (old, cur), cand)
                    rec['mode'] = 'direction_search'
                    return rec
                self.VT2[t_k] = old
        return None

    def _run_round(self):
        todo = [fi for fi in self.faces if abs(self.a2_of(fi, self.VT2)) <= self.thresh]
        if not todo:
            return False, False
        progress = False
        for fi in todo:
            r0 = self._audit()
            cur = self.a2_of(fi, self.VT2)
            ft = [int(t) for t in self.FT[fi]]
            usage = {t: sum(1 for f2 in self.faces for tt in self.FT[f2] if int(tt) == t) for t in ft}
            for k in sorted(range(3), key=lambda i: (usage[ft[i]], ft[i])):
                rec = self._try_vertex(fi, k, cur, r0)
                if rec is not None:
                    self.moved.append(rec)
                    progress = True
                    break
        return True, progress

    def run(self):
        rounds = 0
        for _ in range(max(1, int(self.cfg["max_rounds"]))):
            rounds += 1
            had_todo, progress = self._run_round()
            if not had_todo or not progress:
                break
        audit = self._audit()
        unfixed = sorted(set(int(t['face']) for t in inj.triangle_faces(self.VT2, self.F, self.FT, self.faces)
                             if abs(t['area2']) <= self.thresh))
        return self.VT2, dict(moved=self.moved, unfixed=unfixed,
                              max_displacement=float(max([m['displacement'] for m in self.moved], default=0.0)),
                              rounds=rounds, audit=audit, legal=bool(exact_legal(audit)),
                              margin_mult=float(self.cfg["margin_mult"]), threshold=float(self.thresh))


def nudge_degenerate_faces(V, VT, F, FT, faces, *legacy, **options):
    """把 chart 内贴着/低于绝对退化阈值的微三角“外推”回合法，不重排、不重建面。

    做法：对每个 |area2| <= area_tol 的三角，挑该 chart 内被引用最少的 UV 顶点当自由顶点，
    沿其对边（另外两个角点连线）的法向外推，使 |area2| 达到 target_mult*area_tol*safety 之上；
    每推一次都对整 chart 做精确审计（含可选重叠对），不合法立即回退换下一个候选顶点。

    margin_mult（默认 1.0 = 旧行为）：把待治范围从 |area2| <= area_tol 放宽到
    |area2| <= margin_mult*area_tol，目标面积2 取 max(target_mult, margin_mult*1.3)*area_tol*safety。
    用途：1e-6 网格 UV 的最小非零 area2 就落在 1e-12 阈值上（内存略高于阈值判合法、12 位落盘后翻成退化），
    传 margin_mult=4.0 可把离阈值不足 4 倍的“刀锋三角”主动抬离阈值。
    这样只动一两个亚像素顶点（量级 ~1e-6 UV），不会像 make_positive_face_uv 那样重建面、
    也不会牵连共享该面的邻面几何。返回 (VT2, report)。

    report: dict(moved=[dict(face, vertex, displacement, area2_before, area2_after)],
                 unfixed=[face...], max_displacement, rounds, audit)
    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    params = options.pop("params", None)
    cfg = normalize_nudge_degenerate_params(params, **options)
    if len(legacy) > len(_NUDGE_LEGACY_KEYS):
        raise TypeError('nudge_degenerate_faces() takes at most %d positional config arguments' % len(_NUDGE_LEGACY_KEYS))
    for key in _NUDGE_LEGACY_KEYS[:len(legacy)]:
        if key in options or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("nudge_degenerate_faces() got multiple values for argument '%s'" % key)
    for key, value in zip(_NUDGE_LEGACY_KEYS, legacy):
        cfg[key] = value
    return _NudgeState((V, VT, F, FT, faces), cfg).run()


def partition_chart_spatial(V, VT, F, FT, faces, zero_tol=1e-12, area_tol=1e-12,
                            eps=1e-12, min_faces=1):
    """按 3D 面心 PCA 主轴中位递归二分非法 chart，直到每片通过精确审计；返回 (pieces, stats)。

    比 partition_chart_legal 的贪心并查集合并更适合 1000+ 面大 chart 的快速拆片；单面仍非法时
    原样返回（由 repair_illegal_charts 做单面正面积修复）。pieces 为面列表的列表，覆盖输入 faces 且不重。
    """
    V = np.asarray(V, float)
    F = np.asarray(F, dtype=object)
    stats = dict(nodes=0, audits=0, max_depth=0)

    def audit(fs):
        stats['audits'] += 1
        return inj.audit_faces(V, VT, F, FT, fs, zero_tol=zero_tol, area_tol=area_tol,
                               eps=eps, include_pairs=False)

    def rec(fs, depth=0):
        stats['nodes'] += 1
        stats['max_depth'] = max(stats['max_depth'], depth)
        fs = [int(x) for x in fs]
        r = audit(fs)
        if exact_legal(r):
            return [fs]
        if len(fs) <= 1 or len(fs) <= int(min_faces):
            return [fs]
        cen = np.asarray([V[[int(x) for x in F[fi]]].mean(0) for fi in fs], float)
        X = cen - cen.mean(0)
        try:
            _w, vec = np.linalg.eigh(X.T @ X)
            proj = X @ vec[:, -1]
        except Exception:
            proj = np.arange(len(fs), dtype=float)
        span = float(proj.max() - proj.min())
        if span < 1e-12:
            order = np.argsort(np.asarray(fs), kind='stable')
        else:
            order = np.argsort(proj, kind='stable')
        half = len(fs) // 2
        A = [fs[i] for i in order[:half]]
        B = [fs[i] for i in order[half:]]
        if not A or not B:
            order = np.argsort(np.asarray(fs), kind='stable')
            half = len(fs) // 2
            A = [fs[i] for i in order[:half]]
            B = [fs[i] for i in order[half:]]
        if not A or not B:
            return [fs]
        return rec(A, depth + 1) + rec(B, depth + 1)

    pieces = rec(list(faces), 0)
    return pieces, stats


def align_vertices_by_vt(V, VT, F, FT):
    """按 (3D 顶点, VT id) 展开为 V/VT 等长网格（xatlas add_mesh(uvs=) 输入约束）。

    返回 (V2, VT2, F2, FT2)，其中 len(V2)==len(VT2)，每个面的 (F2[fi][k], FT2[fi][k]) 索引一一对应；
    只复制角点、不改 3D 坐标或 UV 值。
    """
    V = np.asarray(V, float)
    VT = np.asarray(VT, float)
    F = np.asarray(F, dtype=object)
    FT = np.asarray(FT, dtype=object)
    V2 = []; VT2 = []; F2 = []; FT2 = []
    mp = {}
    for fi in range(len(F)):
        row = []
        for v, t in zip(F[fi], FT[fi]):
            key = (int(v), int(t))
            if key not in mp:
                mp[key] = len(V2)
                V2.append(V[int(v)].copy())
                VT2.append(VT[int(t)].copy())
            row.append(mp[key])
        F2.append(row)
        FT2.append(list(row))
    return (np.asarray(V2, float), np.asarray(VT2, float),
            np.array(F2, dtype=object), np.array(FT2, dtype=object))


_REPAIR_ILLEGAL_DEFAULTS = {
    "zero_tol": 1e-12, "area_tol": 1e-12, "eps": 1e-12,
    "greedy_max_faces": 256, "verbose": False, "return_lineage": False,
}
_REPAIR_ILLEGAL_LEGACY_KEYS = (
    "zero_tol", "area_tol", "eps", "greedy_max_faces", "verbose", "return_lineage",
)
normalize_repair_illegal_params = _uv_params.make_param_normalizer(
    _REPAIR_ILLEGAL_DEFAULTS, "repair_illegal_charts")


class _RepairIllegalState:
    def __init__(self, mesh, cfg):
        V, VT, F, FT = mesh
        self.t0 = time.time()
        self.cfg = cfg
        self.V = V
        self.F = np.asarray(F, dtype=object)
        if any(len(row) != 3 for row in self.F):
            raise ValueError('repair_illegal_charts requires triangulated faces')
        self.VT = np.asarray(VT, float)
        self.FTl = [[int(x) for x in row] for row in FT]
        self.nf = len(self.F)
        sum_uv = 0.0; sum_3d = 0.0
        for fi in range(self.nf):
            f = [int(x) for x in self.F[fi]]
            a3 = 0.5 * float(np.linalg.norm(np.cross(self.V[f[1]] - self.V[f[0]], self.V[f[2]] - self.V[f[0]])))
            t = self.FTl[fi]
            au = abs(0.5 * float(inj._tri_area2(self.VT[t])))
            sum_uv += au; sum_3d += a3
        self.global_scale2 = (sum_uv / sum_3d) if sum_3d > 1e-18 else 1.0
        self.fixed_single = 0
        self.groups = inj.chart_groups_from_corners(self.F, self.FTl, list(range(self.nf)))
        self.charts = []  # dict(faces=[...], fixed={fi: new_uv})
        self.split_info = []
        self.n_bad_in = 0; self.bad_faces_in = 0; self.max_parent = 0
        self.split_nodes = 0; self.split_audits = 0; self.max_depth = 0
        self.greedy_parents = 0; self.spatial_parents = 0

    def _audit(self, faces):
        cfg = self.cfg
        return inj.audit_faces(self.V, self.VT, self.F, self.FTl, faces,
                               zero_tol=cfg["zero_tol"], area_tol=cfg["area_tol"],
                               eps=cfg["eps"], include_pairs=False)

    def _single_fixed(self, fi):
        fi = int(fi)
        self.fixed_single += 1
        uv = self.VT[[int(t) for t in self.FTl[fi]]]
        vv = [int(x) for x in self.F[fi]]
        a3 = 0.5 * float(np.linalg.norm(np.cross(self.V[vv[1]] - self.V[vv[0]], self.V[vv[2]] - self.V[vv[0]])))
        return dict(faces=[fi], fixed={fi: make_positive_face_uv(
            uv, target_area=max(1e-10, a3 * self.global_scale2), area_tol=self.cfg["area_tol"])})

    def _split_bad_chart(self, faces):
        cfg = self.cfg
        if len(faces) <= 1:
            return [list(faces)]
        if len(faces) <= int(cfg["greedy_max_faces"]):
            pieces = partition_chart_legal(self.V, self.VT, self.F, self.FTl, faces,
                                           zero_tol=cfg["zero_tol"], area_tol=cfg["area_tol"],
                                           eps=cfg["eps"])
            self.greedy_parents += 1
            return pieces
        pieces, st = partition_chart_spatial(self.V, self.VT, self.F, self.FTl, faces,
                                             zero_tol=cfg["zero_tol"], area_tol=cfg["area_tol"],
                                             eps=cfg["eps"])
        self.spatial_parents += 1
        self.split_nodes += st['nodes']; self.split_audits += st['audits']
        self.max_depth = max(self.max_depth, st['max_depth'])
        return pieces

    def _register_piece(self, pc):
        rr = self._audit(pc)
        if exact_legal(rr):
            self.charts.append(dict(faces=list(pc), fixed={}))
            return 1
        if len(pc) == 1:
            self.charts.append(self._single_fixed(pc[0]))
            return 1
        nsub = 0
        for fi in pc:
            rf = self._audit([int(fi)])
            if exact_legal(rf):
                self.charts.append(dict(faces=[int(fi)], fixed={}))
            else:
                self.charts.append(self._single_fixed(fi))
            nsub += 1
        return nsub

    def _process_charts(self):
        for gi, faces in enumerate(self.groups):
            r = self._audit(faces)
            if exact_legal(r):
                self.charts.append(dict(faces=list(faces), fixed={}, parent=gi))
                continue
            self.n_bad_in += 1; self.bad_faces_in += len(faces); self.max_parent = max(self.max_parent, len(faces))
            start_idx = len(self.charts)
            pieces = self._split_bad_chart(faces)
            nsub = 0
            for pc in pieces:
                nsub += self._register_piece(pc)
            for ch in self.charts[start_idx:]:
                ch['parent'] = gi
            self.split_info.append(dict(parent=gi, nfaces=len(faces), nsub=nsub))

    def _rebuild_vt(self):
        VTnew = [np.asarray(x, float).copy() for x in self.VT]
        FTnew = [[int(x) for x in row] for row in self.FTl]
        for ch in self.charts:
            mp = {}
            for fi in ch['faces']:
                row = []
                fixed_uv = ch['fixed'].get(int(fi))
                for k, t in enumerate(self.FTl[int(fi)]):
                    old = int(t)
                    key = ('fixed', int(fi), k) if fixed_uv is not None else old
                    if key not in mp:
                        mp[key] = len(VTnew)
                        if fixed_uv is not None:
                            VTnew.append(np.asarray(fixed_uv[k], float))
                        else:
                            VTnew.append(self.VT[old].copy())
                    row.append(mp[key])
                FTnew[int(fi)] = row
        return np.asarray(VTnew, float), np.array(FTnew, dtype=object)

    def run(self):
        cfg = self.cfg
        self._process_charts()
        face_parent = [-1] * self.nf
        if cfg["return_lineage"]:
            for ch in self.charts:
                for fi in ch['faces']:
                    face_parent[int(fi)] = int(ch['parent'])
        VTn, FTn = self._rebuild_vt()
        groups2 = inj.chart_groups_from_corners(self.F, FTn, list(range(self.nf)))
        bad = 0
        for faces in groups2:
            rr = inj.audit_faces(self.V, VTn, self.F, FTn, faces, zero_tol=cfg["zero_tol"],
                                 area_tol=cfg["area_tol"], eps=cfg["eps"], include_pairs=False)
            if not exact_legal(rr):
                bad += 1
        stats = dict(charts_in=len(self.groups), bad_in=self.n_bad_in, bad_faces_in=self.bad_faces_in,
                     max_bad_parent_faces=self.max_parent, charts_out=len(self.charts),
                     actual_charts=len(groups2), bad_out=bad, subcharts=sum(x['nsub'] for x in self.split_info),
                     split_nodes=self.split_nodes, split_audits=self.split_audits, max_depth=self.max_depth,
                     greedy_parents=self.greedy_parents, spatial_parents=self.spatial_parents,
                     greedy_max_faces=int(cfg["greedy_max_faces"]),
                     fixed_single_faces=self.fixed_single, elapsed_s=round(time.time() - self.t0, 2),
                     split=self.split_info)
        if cfg["verbose"]:
            print('repair_illegal_charts:', {k: v for k, v in stats.items() if k != 'split'}, flush=True)
        if cfg["return_lineage"]:
            return VTn, FTn, stats, face_parent
        return VTn, FTn, stats


def repair_illegal_charts(V, VT, F, FT, *legacy, **options):
    """整图预修复：把所有非法 chart 变成精确合法 chart，返回 (VTn, FTn, stats)。

    - 合法 chart 原样保留（UV 坐标/形状不变）；
    - 面数 <= greedy_max_faces 的非法 chart 用 partition_chart_legal 邻接贪心合并（保留更多相邻面、少拆片）；
      更大的 chart 用 partition_chart_spatial 按 PCA 主轴递归二分（避免 O(N²) 合并卡死）；greedy_max_faces=0 强制全空间切分；
    - 单面非法（负面积/UV 退化）用 make_positive_face_uv 修复，退化目标面积按全图 UV/3D 面积尺度估计；
    - 每个最终 chart 分配独立 VT id，使下游 seam-split/xatlas 识别为独立岛。
    输入 F 需为三角面；3D 几何 V/F 不变，仅 FT/VT 变化。
    return_lineage=True 时额外返回 face_parent 列表（每个输入面所属的原始输入 chart 序号），供后续同父 chart 合并。
    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    params = options.pop("params", None)
    cfg = normalize_repair_illegal_params(params, **options)
    if len(legacy) > len(_REPAIR_ILLEGAL_LEGACY_KEYS):
        raise TypeError('repair_illegal_charts() takes at most %d positional config arguments' % len(_REPAIR_ILLEGAL_LEGACY_KEYS))
    for key in _REPAIR_ILLEGAL_LEGACY_KEYS[:len(legacy)]:
        if key in options or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("repair_illegal_charts() got multiple values for argument '%s'" % key)
    for key, value in zip(_REPAIR_ILLEGAL_LEGACY_KEYS, legacy):
        cfg[key] = value
    state = _RepairIllegalState((V, VT, F, FT), cfg)
    result = state.run()
    return result


def split_charts_to_seams(V, VT, F, FT, chart_faces):
    """按 chart 复制 V/VT 缝点，返回 (Vn,VTn,Fn,FTn,face_chart_id)。用于让 packer 识别独立岛。"""
    Vn, VTn = [], []
    Fn = [None] * len(F)
    FTn = [None] * len(FT)
    fcid = [None] * len(F)
    for cid, faces in enumerate(chart_faces):
        mpv, mpt = {}, {}
        for fi in faces:
            rv, rt = [], []
            for v, t in zip(F[int(fi)], FT[int(fi)]):
                kv, kt = int(v), int(t)
                if kv not in mpv:
                    mpv[kv] = len(Vn); Vn.append(np.asarray(V[kv], float).copy())
                if kt not in mpt:
                    mpt[kt] = len(VTn); VTn.append(np.asarray(VT[kt], float).copy())
                rv.append(mpv[kv]); rt.append(mpt[kt])
            Fn[int(fi)] = rv; FTn[int(fi)] = rt; fcid[int(fi)] = cid
    if any(x is None for x in Fn) or any(x is None for x in FTn):
        raise ValueError('chart_faces 未覆盖全部面')
    return (np.asarray(Vn, float), np.asarray(VTn, float),
            np.array(Fn, dtype=object), np.array(FTn, dtype=object), fcid)


def split_shared_uv_indices(VT, FT, chart_faces):
    """只拆分跨 chart 共用的 VT 索引，返回新 (VT, FT)，不复制 3D 顶点。

    chart_faces 是要隔离的、不重叠的面集合；未选面保留原索引。
    原索引留给未选面或首个引用它的分组，后续分组按原 VT 索引顺序追加拷贝。
    """
    groups = [tuple(map(int, faces)) for faces in chart_faces]
    selected = [fi for faces in groups for fi in faces]
    if any(fi < 0 or fi >= len(FT) for fi in selected) or len(set(selected)) != len(selected):
        raise ValueError('chart_faces must contain disjoint valid face indices')
    uv = np.asarray(VT)
    corners = [list(row) for row in FT]
    ids_by_chart, used = _chart_uv_references(FT, groups)
    clones = []
    for faces, ids in zip(groups, ids_by_chart):
        if ids and (ids[0] < 0 or ids[-1] >= len(uv)):
            raise ValueError('selected face has an invalid UV index')
        remap = {}
        for t in ids:
            if t in used:
                remap[t] = len(uv) + len(clones)
                clones.append(t)
            used.add(t)
        if remap:
            for fi in faces:
                corners[fi] = [remap.get(t, t) for t in corners[fi]]
    return np.concatenate((uv, uv[clones])), np.array(corners, dtype=object)


def canonicalize_whole_negative_charts(V, VT, F, FT, groups=None):
    """在 bbox 内镜像回正独占 UV 索引的负向 chart；返回 (VT2, mirrored_chart_ids)。"""
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    _, movable = _chart_uv_ownership(FT, groups)
    mirrored = []
    for ci, faces in enumerate(groups):
        if movable[ci] and _chart_signed_uv_area(VT2, F, FT, faces) < 0.0:
            VT2 = mirror_chart_uv(VT2, F, FT, faces, axis=0)
            mirrored.append(ci)
    return VT2, mirrored


def _tri_records(VT, F, FT, groups, min_area2=2e-12):
    """收集参与全图重叠扫描的三角记录；|area2| <= min_area2 的三角跳过。

    跳过本身是安全的：overlap 判定门槛是「重叠面积 > area_tol」，而 |area2| <= 2·area_tol 的三角
    自身面积 <= area_tol，不可能贡献一对超过门槛的重叠。但 min_area2 必须随 area_tol 联动
    （不能写死 2e-12，否则 area_tol 调小后会把本可判出重叠的三角静默漏掉）。
    返回的条数即 whole_atlas_audit.triangles（“参与扫描的三角数”，不是网格总三角数）。
    """
    thr = float(min_area2)
    VT = np.asarray(VT, float)
    # 先把全部扇区三角的角点索引收齐，再用一次 numpy 花式索引 + 向量化鞋带公式算 area2，
    # 避免逐三角构造 (3,2) numpy 小数组（51k 次）。顺序仍为 chart → face → fan，逐值与旧实现相同。
    gi_l = []; face_l = []; t0 = []; t1 = []; t2 = []
    for ci, faces in enumerate(groups):
        for fi in faces:
            fi = int(fi)
            n = len(F[fi])
            if n < 3:
                continue
            ft = [int(x) for x in FT[fi]]
            a = ft[0]
            for k in range(1, n - 1):
                gi_l.append(ci); face_l.append(fi)
                t0.append(a); t1.append(ft[k]); t2.append(ft[k + 1])
    if not t0:
        return []
    P = VT[np.array([t0, t1, t2], np.int64)]          # (3, m, 2)
    a2 = ((P[1, :, 0] - P[0, :, 0]) * (P[2, :, 1] - P[0, :, 1])
          - (P[1, :, 1] - P[0, :, 1]) * (P[2, :, 0] - P[0, :, 0]))
    keep = np.nonzero(np.abs(a2) > thr)[0]
    if keep.size == 0:
        return []
    pts = np.stack([P[0], P[1], P[2]], axis=1)        # (m, 3, 2)
    a2l = a2.tolist()
    return [dict(face=face_l[t], gi=gi_l[t], pts=pts[t], a2=a2l[t]) for t in keep.tolist()]


def find_cross_chart_overlaps(VT, F, FT, groups=None, area_tol=1e-12, eps=1e-12, max_pairs=200000):
    """全图精确重叠中只保留跨 chart 对；返回 list[(chart_a,chart_b,area)]。"""
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    tris = _tri_records(VT, F, FT, groups, min_area2=2.0 * float(area_tol))
    pairs, _area, _by = inj.find_overlaps(tris, area_tol=area_tol, eps=eps, max_pairs=max_pairs)
    out = []
    for a, b, ar in pairs:
        ga, gb = tris[a]['gi'], tris[b]['gi']
        if ga != gb:
            out.append((ga, gb, float(ar)))
    return out


_REPAIR_CROSS_PAIR_LIMIT = 200_000


def _scan_cross_chart_overlaps(VT, F, FT, groups, *, max_pairs=None):
    """修复候选只计跨岛相交；达到上限的清单不能用于排除其它邻岛。"""
    if max_pairs is None:
        max_pairs = _REPAIR_CROSS_PAIR_LIMIT
    tris = _tri_records(VT, F, FT, groups, min_area2=2e-12)
    chart_ids = [t['gi'] for t in tris]
    pairs, _, _ = inj.find_overlaps(tris, max_pairs=max_pairs, hard_cap=True, group_ids=chart_ids)
    return [(chart_ids[a], chart_ids[b], ar) for a, b, ar in pairs], len(pairs) >= max_pairs


def _scan_pairs(VT, F, FT, groups, scan_tol, eps=1e-12, max_pairs=200000):
    """一次 find_overlaps 全图扫描（按 scan_tol 枚举所有正重叠对），供 whole/dormant 共用，
    避免同一图集在同一阈值口径附近扫两遍。返回 dict(tris, pairs, pair_area, truncated)。"""
    scan_tol = float(scan_tol)
    tris = _tri_records(VT, F, FT, groups, min_area2=2.0 * scan_tol)
    pairs, parea, _by = inj.find_overlaps(tris, area_tol=scan_tol, eps=eps, max_pairs=max_pairs)
    return dict(tris=tris, pairs=pairs, pair_area=float(parea),
                truncated=bool(len(pairs) >= int(max_pairs)), scan_tol=scan_tol)


def _scan_pairs_dual(VT, F, FT, groups, scan_tol, area_tol, eps=1e-12, max_pairs=200000):
    """一趟扫描同时得到 scan_tol（低门槛）与 area_tol（whole 门槛）两份全图对；口径与分别调
    _scan_pairs 逐项一致（各自 max_pairs 软上限 break 行为独立保持）。返回 (scan, area_scan)：
    scan 供 dormant；area_scan 带 exact=True（pairs 已是 area_tol 扫描结果，whole 直接复用不再重扫）。
    仅当两门槛都触发截断/高密度重叠时省一次全图扫描；否则额外开销只是对 >area_tol 的对计数。"""
    scan_tol = float(scan_tol); area_tol = float(area_tol)
    if scan_tol > area_tol:
        raise ValueError('scan_tol must be <= area_tol')
    tris = _tri_records(VT, F, FT, groups, min_area2=2.0 * scan_tol)
    p1, s1, _b1, p2, s2, _b2 = inj.find_overlaps(
        tris, area_tol=scan_tol, eps=eps, max_pairs=max_pairs, second_tol=area_tol)
    scan = dict(tris=tris, pairs=p1, pair_area=float(s1),
                truncated=bool(len(p1) >= int(max_pairs)), scan_tol=scan_tol)
    area_scan = dict(tris=tris, pairs=p2, pair_area=float(s2),
                     truncated=bool(len(p2) >= int(max_pairs)), scan_tol=area_tol, exact=True)
    return scan, area_scan


def subthreshold_overlap_audit(VT, F, FT, groups=None, area_tol=1e-12, eps=1e-12,
                               flag_frac=0.25, max_pairs=200000, scan=None):
    """灰区重叠审计：枚举 0 < 重叠面积 <= area_tol 的「休眠」正重叠对（被绝对容忍阈值放行的对）。

    为什么需要：whole_atlas_audit / audit_faces 的合法判定是「重叠面积 > area_tol 才算一对」，
    于是 (0, area_tol] 的正重叠静默通过。实测蛋糕合法图集有 49 对（全在同 chart 内，最大 0.98×tol，
    集中在 chart 2715/2861/2272/2502/2119 等 11 张；修复 SAT/clip_area eps 浅重叠漏判前为 39 对）；其中 chart 2119 的 face 17402（|area2|=1.32×tol）
    与 2009 重叠 0.66×tol——它一半面积埋在 2009 里，放大 1.24× 即翻成非法。这类对在放大/重摊/舍入
    任何改动下最先翻车，应在「合法」之外单独报告。

    做法：不随 area_tol 截断三角——用 scan_tol=area_tol*1e-6（下限 1e-30）调 find_overlaps 枚举所有正重叠，
    再把面积 <= area_tol 的收进休眠对；area > flag_frac*area_tol 的记为 flagged（离翻线不足 1/flag_frac 倍）。
    返回 dict：dormant_pairs / dormant_cross_chart / dormant_max_area / dormant_max_frac /
    dormant_flagged / dormant_flagged_detail / scanned_triangles / area_tol / flag_frac / truncated。
    """
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    area_tol = float(area_tol); flag_frac = float(flag_frac)
    scan_tol = max(1e-30, area_tol * 1e-6)
    if scan is not None:
        tris = scan['tris']; pairs = scan['pairs']
    else:
        tris = _tri_records(VT, F, FT, groups, min_area2=2.0 * scan_tol)
        pairs, _parea, _by = inj.find_overlaps(tris, area_tol=scan_tol, eps=eps, max_pairs=max_pairs)
    items = []
    for a, b, ar in pairs:
        if ar <= 0.0 or ar > area_tol:
            continue
        ta, tb = tris[a], tris[b]
        items.append(dict(face_a=int(ta['face']), face_b=int(tb['face']),
                          chart_a=int(ta['gi']), chart_b=int(tb['gi']),
                          area=float(ar), frac_of_tol=float(ar / area_tol if area_tol > 0 else 0.0)))
    items.sort(key=lambda d: (-d['area'], d['face_a'], d['face_b']))
    mx = max([d['area'] for d in items], default=0.0)
    flagged = [d for d in items if d['area'] > flag_frac * area_tol]
    return dict(scanned_triangles=len(tris), area_tol=area_tol, flag_frac=flag_frac,
                dormant_pairs=len(items),
                dormant_cross_chart=int(sum(1 for d in items if d['chart_a'] != d['chart_b'])),
                dormant_max_area=float(mx),
                dormant_max_frac=float(mx / area_tol if area_tol > 0 else 0.0),
                dormant_flagged=len(flagged), dormant_flagged_detail=flagged,
                truncated=(bool(scan['truncated']) if scan is not None
                           else bool(len(pairs) >= int(max_pairs))))


def _chart_tris(VT, F, FT, faces):
    out = []
    for fi in faces:
        fi = int(fi); f = [int(x) for x in F[fi]]; ft = [int(x) for x in FT[fi]]
        for k in range(1, len(f) - 1):
            pts = np.array([VT[ft[0]], VT[ft[k]], VT[ft[k + 1]]], float)
            if abs((pts[1, 0] - pts[0, 0]) * (pts[2, 1] - pts[0, 1])
                   - (pts[1, 1] - pts[0, 1]) * (pts[2, 0] - pts[0, 0])) > 2e-12:
                out.append(pts)
    return out


def _pair_overlap(ta, tb, area_tol=1e-12, eps=1e-12):
    n = 0; s = 0.0
    for a in ta:
        amin, amax = a.min(0), a.max(0)
        for b in tb:
            if (b[:, 0].max() < amin[0] - eps or b[:, 0].min() > amax[0] + eps
                    or b[:, 1].max() < amin[1] - eps or b[:, 1].min() > amax[1] + eps):
                continue
            ok, ar = inj.tri_positive_overlap(a, b, area_tol=area_tol, eps=eps)
            if ok:
                n += 1; s += ar
    return n, s


def _scale_chart(VT, faces, F, FT, factor):
    tids = sorted({int(t) for fi in faces for t in FT[int(fi)]})
    if not tids:
        return
    p = VT[tids]; cen = p.mean(0)
    VT[tids] = (p - cen) * factor + cen


def _chart_uv_ids(FT, faces):
    return sorted({int(t) for fi in faces for t in FT[int(fi)]})


def _chart_uv_references(FT, groups):
    ids_by_chart = [_chart_uv_ids(FT, faces) for faces in groups]
    covered = {int(fi) for faces in groups for fi in faces}
    outside = {int(t) for fi, row in enumerate(FT) if fi not in covered for t in row}
    return ids_by_chart, outside


def _chart_uv_ownership(FT, groups):
    ids_by_chart, outside = _chart_uv_references(FT, groups)
    owners = collections.Counter(t for ids in ids_by_chart for t in ids)
    movable = [all(t >= 0 and owners[t] == 1 and t not in outside for t in ids)
               for ids in ids_by_chart]
    return ids_by_chart, movable


def _chart_repair_target(a, b, groups, movable):
    return min((c for c in (a, b) if movable[c]), key=lambda c: (len(groups[c]), c), default=None)


def _chart_bbox_from_ids(VT, ids):
    p = VT[ids]
    return p.min(0), p.max(0)


def _chart_collides_all(VT, tgt, groups, bboxes, F, FT, area_tol=1e-12, eps=1e-12,
                        *, candidate_bbox=None):
    """精确检查 target chart 是否与任意其它 chart 有正面积 UV 相交（bbox 预筛）。"""
    tlo, thi = bboxes[tgt] if candidate_bbox is None else candidate_bbox
    ta = _chart_tris(VT, F, FT, groups[tgt])
    for oc, faces in enumerate(groups):
        if oc == tgt:
            continue
        olo, ohi = bboxes[oc]
        if (ohi[0] < tlo[0] - eps or olo[0] > thi[0] + eps
                or ohi[1] < tlo[1] - eps or olo[1] > thi[1] + eps):
            continue
        tb = _chart_tris(VT, F, FT, faces)
        n, _s = _pair_overlap(ta, tb, area_tol=area_tol, eps=eps)
        if n:
            return True
    return False


def _raster_occupancy(VT, F, FT, exclude_faces, grid_res):
    """栅格化除 exclude_faces 外所有三角面到 grid_res² 占位图（返回 0/1 uint8；失败返回 None）。"""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    R = int(grid_res); P = R - 1
    img = Image.new('L', (R, R), 0); dr = ImageDraw.Draw(img)
    exclude = set(int(x) for x in exclude_faces)
    for fi in range(len(F)):
        if fi in exclude:
            continue
        pts = [(float(VT[int(t)][0]) * P, float(VT[int(t)][1]) * P) for t in FT[fi]]
        if len(pts) >= 3:
            dr.polygon(pts, fill=1)
    return np.asarray(img, dtype=np.uint8)


def _find_free_shifts(VT, F, FT, faces, occ, grid_res, pad_px=2, top_k=8):
    """在占位图 occ 的空闲区域为 chart 找保持原尺寸/朝向的平移（返回 [(delta_u, delta_v), ...] 按离原位近到远）。

    occ 应已排除该 chart 自身；先对 occupancy 做 pad_px 膨胀（给切缝留间距），再把 chart 自身形状
    栅格成模板做 FFT 互相关；相关为 0 的位置即模板不压占任何其它 chart 的像素。scipy/PIL 缺失或
    无空闲位置时返回 []，调用方回退到最小缩放。
    """
    try:
        from PIL import Image, ImageDraw
        from scipy.ndimage import binary_dilation
        from scipy.signal import fftconvolve
    except Exception:
        return []
    R = int(grid_res); P = R - 1
    dilated = binary_dilation(occ.astype(bool), structure=np.ones((2 * pad_px + 1, 2 * pad_px + 1), dtype=bool))
    if dilated.all():
        return []
    ids = _chart_uv_ids(FT, faces)
    if not ids:
        return []
    p = VT[ids]; mn = p.min(0); mx = p.max(0)
    bw = int(np.ceil((mx[0] - mn[0]) * P)) + 1
    bh = int(np.ceil((mx[1] - mn[1]) * P)) + 1
    margin = 4
    canvas_w = min(R, bw + 2 * margin); canvas_h = min(R, bh + 2 * margin)
    tm_img = Image.new('L', (canvas_w, canvas_h), 0); td = ImageDraw.Draw(tm_img)
    for fi in faces:
        pts = [(float((VT[int(t)][0] - mn[0]) * P) + margin,
                float((VT[int(t)][1] - mn[1]) * P) + margin) for t in FT[int(fi)]]
        if len(pts) >= 3:
            td.polygon(pts, fill=1)
    tm = np.asarray(tm_img, dtype=np.float32)
    ys, xs = np.nonzero(tm > 0)
    if len(ys) == 0:
        # 亚像素极小 UV 面在栅格上没落点：退化为 bbox 中心 1×1 模板
        tmc = np.ones((1, 1), dtype=np.float32)
        y0 = x0 = margin + max(0, min(canvas_h, canvas_w) // 2)
        # 用真实局部中心作为基准偏移
        cy = int(round(float(np.mean((VT[ids][:, 1] - mn[1]) * P)))) + margin
        cx = int(round(float(np.mean((VT[ids][:, 0] - mn[0]) * P)))) + margin
        y0, x0 = min(max(cy, 0), canvas_h - 1), min(max(cx, 0), canvas_w - 1)
    else:
        y0, x0 = int(ys.min()), int(xs.min())
        tmc = tm[y0:int(ys.max()) + 1, x0:int(xs.max()) + 1]
    th, tw = tmc.shape
    if th > R or tw > R:
        return []
    # 相关：valid 输出 (R-th+1, R-tw+1)，==0 即模板覆盖的像素均在空闲区
    conv = fftconvolve(dilated.astype(np.float32), tmc[::-1, ::-1], mode='valid')
    free = conv < 0.5
    if not free.any():
        return []
    fy, fx = np.nonzero(free)
    base_x = float(mn[0] * P + x0 - margin)
    base_y = float(mn[1] * P + y0 - margin)
    pref_x = base_x  # 原位模板左上角对应的列
    pref_y = base_y
    d2 = (fx - pref_x) ** 2 + (fy - pref_y) ** 2
    if len(d2) > top_k:
        order = np.argpartition(d2, top_k - 1)[:top_k]
        order = order[np.argsort(d2[order])]
    else:
        order = np.argsort(d2)
    out = []
    for k in order:
        col = float(fx[k]); row = float(fy[k])
        du = (col - base_x) / P
        dv = (row - base_y) / P
        if abs(du) < 1e-12 and abs(dv) < 1e-12:
            continue
        out.append((du, dv))
    return out


def _chart_bboxes(VT, ids_by_chart):
    return [_chart_bbox_from_ids(VT, ids) if ids else (np.zeros(2), np.zeros(2))
            for ids in ids_by_chart]


def _verified_chart_translation(VT, F, FT, groups, tgt, ids, bboxes, grid_res, pad_px, *,
                                unit_tile=False, max_shift=None):
    occ = _raster_occupancy(VT, F, FT, groups[tgt], grid_res)
    if occ is None:
        return None
    for du, dv in _find_free_shifts(VT, F, FT, groups[tgt], occ, grid_res, pad_px=pad_px):
        if max_shift is not None and np.hypot(du, dv) > max_shift:
            continue
        trial = VT.copy()
        trial[ids] += np.array([du, dv], float)
        box = _chart_bbox_from_ids(trial, ids)
        if unit_tile and (np.any(box[0] < -1e-12) or np.any(box[1] > 1 + 1e-12)):
            continue
        if not _chart_collides_all(trial, tgt, groups, bboxes, F, FT, candidate_bbox=box):
            return trial, box, [float(du), float(dv)]
    return None


def relocate_uv_chart_transaction(VT, F, FT, target_face, *, max_shift, grid_res=2048, pad_px=2):
    """尝试独立平移目标面的 chart；仅在消除该 chart 所有跨岛相交时返回新 (VT, FT)。

    返回 (VT, FT, receipt)。不修改 3D 拓扑；不保证整张图集合法。
    max_shift 为 UV 平面位移上限；只有显式传 None 才允许任意距离。
    无可用位置时返回原 UV 数组和原角点索引，不保留临时拆分。
    """
    if not 0 <= target_face < len(F) or grid_res < 2 or pad_px < 0:
        raise ValueError('invalid target face or relocation raster parameters')
    if max_shift is not None and (not np.isfinite(max_shift) or max_shift < 0):
        raise ValueError('max_shift must be finite and nonnegative or None')
    uv = np.asarray(VT, dtype=float)
    if uv.ndim != 2 or uv.shape[1] != 2 or not np.isfinite(uv).all():
        raise ValueError('relocation requires finite UV coordinates')
    if len(F) != len(FT) or any(len(f) != len(ft) for f, ft in zip(F, FT)):
        raise ValueError('relocation requires one UV index per face corner')
    groups = inj.chart_groups_from_corners(F, FT)
    tgt = next(i for i, faces in enumerate(groups) if target_face in faces)
    ids_by_chart = [_chart_uv_ids(FT, faces) for faces in groups]
    if any(ids and ids[-1] >= len(uv) for ids in ids_by_chart):
        raise ValueError('relocation requires valid UV indices')
    bboxes = _chart_bboxes(uv, ids_by_chart)
    receipt = dict(target_face=int(target_face), target_chart=tgt, added_uvs=0,
                   max_shift=None if max_shift is None else float(max_shift))
    if not _chart_collides_all(uv, tgt, groups, bboxes, F, FT):
        return VT, FT, dict(receipt, status='NO_OVERLAP')
    staged_uv, staged_ft = split_shared_uv_indices(uv, FT, [groups[tgt]])
    ids = _chart_uv_ids(staged_ft, groups[tgt])
    # Index isolation has not changed per-corner positions, so original bboxes remain valid.
    move = _verified_chart_translation(staged_uv, F, staged_ft, groups, tgt, ids, bboxes,
                                       grid_res, pad_px, unit_tile=True, max_shift=max_shift)
    if move is None:
        return VT, FT, dict(receipt, status='NO_VALID_PLACEMENT')
    moved, _, delta = move
    return moved, staged_ft, dict(receipt, status='RELOCATED', delta=delta, added_uvs=len(moved) - len(uv))


def relocate_cross_uv_overlaps(V, VT, F, FT, groups=None, grid_res=2048, pad_px=2,
                               search_factors=(0.999, 0.99, 0.97, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.6, 0.5, 0.4, 0.3),
                               max_iters=30):
    """优先平移碰撞 chart 到空闲区域（保持尺寸/形状/畸变不变），放不下才最小缩放。

    只移动独占 UV 索引的 chart；未修复的碰撞由最终审计判断。
    返回 (VT2, fixes)；fixes 每条含 action='relocate'（带 delta）或 'shrink' / 'both'。
    """
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    fixes = []
    ids_by_chart, movable = _chart_uv_ownership(FT, groups)
    bboxes = _chart_bboxes(VT2, ids_by_chart)

    def _collides_with_tmp(VTtmp, tgt, others):
        ta = _chart_tris(VTtmp, F, FT, groups[tgt])
        for oc in others:
            tb = _chart_tris(VT2, F, FT, groups[oc])
            n, _s = _pair_overlap(ta, tb)
            if n:
                return True
        return False

    for it in range(max_iters):
        cross, saturated = _scan_cross_chart_overlaps(VT2, F, FT, groups)
        if not cross:
            break
        pair_area = {}; colliders = {}
        for ga, gb, ar in cross:
            key = (ga, gb) if ga < gb else (gb, ga)
            pair_area[key] = pair_area.get(key, 0.0) + float(ar)
            colliders.setdefault(ga, set()).add(gb)
            colliders.setdefault(gb, set()).add(ga)
        pairs = sorted(pair_area.items(), key=lambda kv: (-kv[1], kv[0]))
        seen = set(); progressed = False
        for (a, b), ar_pair in pairs:
            if a in seen or b in seen:
                continue
            tgt = _chart_repair_target(a, b, groups, movable)
            if tgt is None:
                continue
            others = [oc for oc in colliders.get(tgt, {b}) if oc != tgt]
            move = _verified_chart_translation(VT2, F, FT, groups, tgt, ids_by_chart[tgt],
                                               bboxes, grid_res, pad_px)
            if move is not None:
                VT2, bboxes[tgt], delta = move
                fixes.append(dict(action='relocate', step=it, target=tgt, delta=delta,
                                  factor=1.0, pair=(a, b), area=float(ar_pair)))
                seen.add(tgt); progressed = True
                continue
            # 2) 无空闲位置：对全部碰撞对象做最小缩放搜索
            ok = False; chosen = None
            for sc in search_factors:
                VTt = VT2.copy(); _scale_chart(VTt, groups[tgt], F, FT, sc)
                if saturated:
                    bbox = _chart_bbox_from_ids(VTt, ids_by_chart[tgt])
                    collides = _chart_collides_all(VTt, tgt, groups, bboxes, F, FT, candidate_bbox=bbox)
                else:
                    collides = _collides_with_tmp(VTt, tgt, others)
                if not collides:
                    VT2 = VTt
                    bboxes[tgt] = _chart_bbox_from_ids(VT2, ids_by_chart[tgt])
                    chosen = float(sc); ok = True; break
            if ok:
                fixes.append(dict(action='shrink', step=it, target=tgt, factor=chosen, pair=(a, b), area=float(ar_pair)))
                seen.add(tgt); progressed = True
            elif not saturated and movable[a] and movable[b]:
                _scale_chart(VT2, groups[a], F, FT, 0.95)
                _scale_chart(VT2, groups[b], F, FT, 0.95)
                bboxes[a] = _chart_bbox_from_ids(VT2, ids_by_chart[a])
                bboxes[b] = _chart_bbox_from_ids(VT2, ids_by_chart[b])
                fixes.append(dict(action='both', step=it, target='both', factor=0.95, pair=(a, b), area=float(ar_pair)))
                seen.add(a); seen.add(b); progressed = True
        if not progressed:
            break
    return VT2, fixes


def resolve_cross_uv_overlaps(V, VT, F, FT, groups=None, max_iters=30,
                              search_factors=(0.999, 0.99, 0.97, 0.95, 0.9, 0.85, 0.8, 0.75, 0.7, 0.6, 0.5, 0.4, 0.3)):
    """收缩可独立移动的较小 chart 消解跨 chart 微小重叠；返回 (VT2, fixes)。

    2026-12-18 优化：按 chart 对去重（原实现按三角对循环，同一对在单轮内会被反复 0.95 回退，
    导致少数 chart 被过度缩小、A p99 抬升）；每对只选较小 chart，对全部当前碰撞对象做
    可行缩放搜索（由大到小找最大可行因子），仍不可行才两者各缩 0.95 一次。最终仍以
    whole_atlas_audit 复核。
    """
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT2 = np.array(VT, float, copy=True)
    fixes = []
    ids_by_chart, movable = _chart_uv_ownership(FT, groups)

    def _collides_with(VTtmp, tgt, others):
        ta = _chart_tris(VTtmp, F, FT, groups[tgt])
        for oc in others:
            tb = _chart_tris(VT2, F, FT, groups[oc])
            n, _s = _pair_overlap(ta, tb)
            if n:
                return True
        return False

    for it in range(max_iters):
        cross, saturated = _scan_cross_chart_overlaps(VT2, F, FT, groups)
        if not cross:
            break
        if saturated:
            bboxes = _chart_bboxes(VT2, ids_by_chart)
        pair_area = {}
        colliders = {}
        for ga, gb, ar in cross:
            key = (ga, gb) if ga < gb else (gb, ga)
            pair_area[key] = pair_area.get(key, 0.0) + float(ar)
            colliders.setdefault(ga, set()).add(gb)
            colliders.setdefault(gb, set()).add(ga)
        pairs = sorted(pair_area.items(), key=lambda kv: (-kv[1], kv[0]))
        seen = set(); progressed = False
        for (a, b), _ar in pairs:
            if a in seen or b in seen:
                continue
            tgt = _chart_repair_target(a, b, groups, movable)
            if tgt is None:
                continue
            others = colliders.get(tgt, {b})
            others = [oc for oc in others if oc != tgt]
            ok = False; chosen = None
            for sc in search_factors:
                VTt = VT2.copy(); _scale_chart(VTt, groups[tgt], F, FT, sc)
                if saturated:
                    bbox = _chart_bbox_from_ids(VTt, ids_by_chart[tgt])
                    collides = _chart_collides_all(VTt, tgt, groups, bboxes, F, FT, candidate_bbox=bbox)
                else:
                    collides = _collides_with(VTt, tgt, others)
                if not collides:
                    VT2 = VTt
                    if saturated:
                        bboxes[tgt] = bbox
                    chosen = float(sc); ok = True; break
            if ok:
                fixes.append(dict(step=it, target=tgt, factor=chosen, pair=(a, b), area=float(_ar)))
                seen.add(tgt); progressed = True
            elif not saturated and movable[a] and movable[b]:
                # 单侧缩到 0.3 仍相交（多为近重合双层皮面）：双方各缩 0.95 一次，下一轮重算
                _scale_chart(VT2, groups[a], F, FT, 0.95)
                _scale_chart(VT2, groups[b], F, FT, 0.95)
                fixes.append(dict(step=it, target='both', factor=0.95, pair=(a, b), area=float(_ar)))
                seen.add(a); seen.add(b); progressed = True
        if not progressed:
            break
    return VT2, fixes

def find_zero_uv_faces(VT, F, FT, zero_tol=1e-12):
    """返回 UV 面积<=zero_tol（含 xatlas 丢弃后全 0）的面 id 列表。"""
    out = []
    for fi in range(len(F)):
        ft = [int(t) for t in FT[fi]]
        if not ft or max(ft) >= len(VT):
            out.append(fi); continue
        uv = VT[ft]; s = 0.0
        for k in range(1, len(uv) - 1):
            s += 0.5 * abs((uv[k, 0] - uv[0, 0]) * (uv[k + 1, 1] - uv[0, 1])
                           - (uv[k, 1] - uv[0, 1]) * (uv[k + 1, 0] - uv[0, 0]))
        if s <= zero_tol:
            out.append(fi)
    return out


def fill_zero_uv_faces(VT, F, FT, faces, reserve_w=0.014, pad=0.0008, tri_half=0.0009, tri_h=0.0018, y_margin=0.02):
    """把丢弃/零 UV 面放进右侧预留条带的独立微三角，返回 (VT2, FT2, meta)。

    仅支持三角面（调用方应已完成三角化）。先将原图整体等比缩到 1-reserve_w，条带
    x∈[1-reserve_w+pad, 1-pad] 内按 4 列网格摆微三角；每个面独享 3 个新 vt，微三角按面角顺序
    保持 raw UV 正面积（单个微 chart 因此 canonical/raw 合法）。
    """
    faces = [int(x) for x in faces]
    if not faces:
        return np.array(VT, float, copy=True), [list(x) for x in FT], dict(filled=0, strip=None)
    non_tri = [fi for fi in faces if len(F[int(fi)]) != 3]
    if non_tri:
        raise ValueError('fill_zero_uv_faces 仅支持三角面，收到非三角面: %r' % non_tri[:5])
    VT2 = np.array(VT, float, copy=True) * (1.0 - reserve_w)
    FT2 = [list(map(int, row)) for row in FT]
    cols = 4
    rows = (len(faces) + cols - 1) // cols
    x0 = 1.0 - reserve_w + pad; x1 = 1.0 - pad
    cellw = (x1 - x0) / cols
    cellh = max(float(tri_h * 2.5), (1.0 - 2 * y_margin) / max(rows, 1))
    used = 0
    for k, fi in enumerate(faces):
        col = k % cols; row = k // cols
        cx = x0 + (col + 0.5) * cellw
        cy = y_margin + (row + 0.5) * cellh
        half = min(tri_half, cellw * 0.35); h = min(tri_h, cellh * 0.6)
        p = np.array([[cx - half, cy - h * 0.5], [cx + half, cy - h * 0.5], [cx, cy + h * 0.5]], float)
        a2 = ((p[1, 0] - p[0, 0]) * (p[2, 1] - p[0, 1])
              - (p[1, 1] - p[0, 1]) * (p[2, 0] - p[0, 0]))
        if a2 < 0:
            p[[1, 2]] = p[[2, 1]]
        start = len(VT2)
        VT2 = np.vstack([VT2, p])
        FT2[fi] = [start, start + 1, start + 2]
        used += 1
    return VT2, FT2, dict(filled=used, strip=[x0, 1.0 - pad, y_margin, 1.0 - y_margin],
                          scale=1.0 - reserve_w, cols=cols, rows=rows)



def fill_zero_uv_faces_free(VT, F, FT, faces, grid_res=2048, pad_px=2,
                            tri_half=0.0009, tri_h=0.0018, spacing_px=None):
    """把零 UV / 丢弃面放进既有图集的空闲区域（不缩放整张图集），保持原图集 UV 坐标与尺度不变。

    与 fill_zero_uv_faces（右侧预留条带 + 整图 ×(1-reserve_w)）互补：当 atlas 利用率 <1 且存在
    空隙时优先用本函数，覆盖率/纹素密度不因整图缩小而损失。做法：栅格化除目标面外的所有面并膨胀
    pad_px 像素 → 欧氏距离变换找离占用区足够远的中心 → 贪心选相互间距足够的空位 → 每个目标三角
    写入 3 个新 vt（独立微 chart）。仅支持三角面。返回 (VT2, FT2, meta)。
    """
    faces = [int(x) for x in faces]
    if not faces:
        return np.array(VT, float, copy=True), [list(x) for x in FT], dict(filled=0, method='free', positions=[])
    non_tri = [fi for fi in faces if len(F[int(fi)]) != 3]
    if non_tri:
        raise ValueError('fill_zero_uv_faces_free 仅支持三角面，收到非三角面: %r' % non_tri[:5])
    try:
        from scipy.ndimage import distance_transform_edt, binary_dilation
    except Exception as e:  # 无 scipy 时由调用方回退到 fill_zero_uv_faces
        raise RuntimeError('fill_zero_uv_faces_free 需要 scipy.ndimage: %s' % e)
    R = int(grid_res); P = R - 1
    occ = _raster_occupancy(np.asarray(VT, float), F, FT, faces, R)
    if occ is None:
        raise RuntimeError('fill_zero_uv_faces_free 需要 PIL 栅格化')
    dil = binary_dilation(occ.astype(bool), structure=np.ones((2 * pad_px + 1, 2 * pad_px + 1), dtype=bool))
    dist = distance_transform_edt(~dil)
    max_rad_px = float(np.hypot(tri_half, tri_h * 0.5) * P)
    r_need = int(np.ceil(max_rad_px)) + 1
    margin = r_need + 2
    if spacing_px is None:
        spacing_px = int(2 * r_need + 4)
    ys, xs = np.nonzero(dist >= float(r_need))
    keep = (ys >= margin) & (ys <= R - 1 - margin) & (xs >= margin) & (xs <= R - 1 - margin)
    ys, xs = ys[keep], xs[keep]
    # 确定性贪心：按距左下角（与原右侧条带偏好接近：x 大优先、y 升序）扫描；保持相互间距 ≥ spacing_px
    order = np.lexsort((ys, -xs))
    chosen = []
    sp2 = float(spacing_px) ** 2
    for k in order:
        cy, cx = int(ys[k]), int(xs[k])
        ok = True
        for (py, px) in chosen:
            if (cy - py) ** 2 + (cx - px) ** 2 < sp2:
                ok = False; break
        if ok:
            chosen.append((cy, cx))
            if len(chosen) >= len(faces):
                break
    if len(chosen) < len(faces):
        raise RuntimeError('fill_zero_uv_faces_free 空闲位置不足：需要 %d 仅找到 %d（grid_res=%d）' % (len(faces), len(chosen), R))
    VT2 = np.array(VT, float, copy=True)
    FT2 = [list(map(int, row)) for row in FT]
    positions = []
    for k, fi in enumerate(faces):
        cy, cx = chosen[k]
        c_u, c_v = cx / float(P), cy / float(P)
        p = np.array([[c_u - tri_half, c_v - tri_h * 0.5],
                      [c_u + tri_half, c_v - tri_h * 0.5],
                      [c_u, c_v + tri_h * 0.5]], float)
        a2 = ((p[1, 0] - p[0, 0]) * (p[2, 1] - p[0, 1])
              - (p[1, 1] - p[0, 1]) * (p[2, 0] - p[0, 0]))
        if a2 < 0:
            p[[1, 2]] = p[[2, 1]]
        start = len(VT2)
        VT2 = np.vstack([VT2, p])
        FT2[fi] = [start, start + 1, start + 2]
        positions.append([round(float(c_u), 6), round(float(c_v), 6)])
    return VT2, FT2, dict(filled=len(faces), method='free', grid_res=R, pad_px=pad_px,
                          r_need_px=r_need, spacing_px=spacing_px, positions=positions)

def xatlas_pack_existing(V, VT, F, FT, padding=2, resolution=2048, brute_force=True,
                         rotate_charts=False, rotate_charts_to_axis=False):
    """用 xatlas 原生 packer 重排已有 UV（必须已是三角面、V/VT 按 chart 拆缝）。返回 packed dict。"""
    import xatlas  # 延迟导入：纯算法测试环境可不装 xatlas
    tris = np.array([[int(v) for v in f] for f in F], dtype=np.uint32)
    if tris.ndim != 2 or tris.shape[1] != 3:
        raise ValueError('xatlas_pack_existing 需要全三角面网格')
    uvs = np.asarray(VT, dtype=np.float32)
    atlas = xatlas.Atlas()
    atlas.add_mesh(np.asarray(V, dtype=np.float32), tris, uvs=uvs)
    co = xatlas.ChartOptions(); co.use_input_mesh_uvs = True
    po = xatlas.PackOptions(); po.bruteForce = bool(brute_force)
    po.rotate_charts = bool(rotate_charts); po.rotate_charts_to_axis = bool(rotate_charts_to_axis)
    po.padding = int(padding); po.resolution = int(resolution)
    atlas.generate(chart_options=co, pack_options=po)
    vm, idx, uv = atlas.get_mesh(0)
    Vp = np.asarray(V, float)[vm]
    Fp = np.array([[int(x) for x in row] for row in idx], dtype=object)
    return dict(V=Vp, VT=np.asarray(uv, float), F=Fp, FT=np.array([list(r) for r in Fp], dtype=object),
                meta=dict(utilization=float(atlas.utilization), xatlas_charts=int(atlas.chart_count)))


def _whole_chart_aggregate(VT, F, FT, groups, zero_tol=1e-12, zero_tol_rel=None,
                           per_chart_pairs=None):
    """whole_atlas_audit 非截断路径的批量等价聚合：一次向量化算全图三角 area2，再按 chart 统计。

    与逐 chart 调 audit_faces(..., include_pairs=False, compute_overlaps=False) 后按
    canonical_flipped_faces / flipped_faces / degenerate_triangles / overlap_pairs /
    canonical_whole_island_mirrored 五键聚合、并以 exact_legal 判 bad_charts 逐值等价
    （同一鞋带公式、同一求和顺序、同一 face_orientation_parity 来源）。
    返回 (agg, bad_charts)；若 FT 存在缺失 UV 角点（-1）返回 None，交调用方走原路径保留报错文案。
    """
    if per_chart_pairs is None:
        per_chart_pairs = {}
    VT = np.asarray(VT, float)
    fan_counts = [max(len(F[fi]) - 2, 0) for fi in range(len(F))]
    t0 = []; t1 = []; t2 = []; ranges = []
    for ci, faces in enumerate(groups):
        s0 = len(t0)
        for fi in faces:
            fi = int(fi)
            ft = [int(x) for x in FT[fi]]
            if any(v < 0 for v in ft):
                return None
            cn = fan_counts[fi]
            if cn <= 0:
                continue
            a = ft[0]
            for k in range(1, cn + 1):
                t0.append(a); t1.append(ft[k]); t2.append(ft[k + 1])
        ranges.append((s0, len(t0)))
    if t0:
        P = VT[np.array([t0, t1, t2], np.int64)]
        vals_all = (((P[1, :, 0] - P[0, :, 0]) * (P[2, :, 1] - P[0, :, 1])
                     - (P[1, :, 1] - P[0, :, 1]) * (P[2, :, 0] - P[0, :, 0])).tolist())
    else:
        vals_all = []
    rel = None if zero_tol_rel is None else float(zero_tol_rel)
    agg = collections.Counter(); bad = []
    for ci, faces in enumerate(groups):
        s0, e0 = ranges[ci]
        vals = vals_all[s0:e0]
        if rel is not None:
            Aabs = sum(0.5 * abs(x) for x in vals)
            zt = rel * Aabs if (Aabs > 0.0 and rel > 0.0) else float(zero_tol)
        else:
            zt = float(zero_tol)
        _par, _be, _nm, rev, _comps = inj.face_orientation_parity(F, faces)
        pos = 0
        deg = 0
        flipped = set(); canon_flipped = set()
        face_canon_sums = []
        for fi in faces:
            fi = int(fi)
            cn = fan_counts[fi]
            if cn <= 0:
                continue
            seg = vals[pos:pos + cn]; pos += cn
            is_rev = fi in rev
            neg = False; cneg = False; fsum = 0.0
            for x in seg:
                if x < -zt:
                    neg = True
                if abs(x) <= zt:
                    deg += 1
                c = -x if is_rev else x
                if c < -zt:
                    cneg = True
                fsum += c
            if neg:
                flipped.add(fi)
            if cneg:
                canon_flipped.add(fi)
            face_canon_sums.append(fsum)
        total_signed = float(sum(vals)) * 0.5
        canon_total = float(sum(face_canon_sums)) * 0.5
        whole_mirrored = bool(len(vals) > 0 and total_signed < 0.0)
        canon_mirrored = bool(len(vals) > 0 and canon_total < 0.0)
        op = int(per_chart_pairs.get(ci, 0))
        agg['canonical_flipped_faces'] += len(canon_flipped)
        agg['flipped_faces'] += len(flipped)
        agg['degenerate_triangles'] += deg
        agg['overlap_pairs'] += op
        agg['canonical_whole_island_mirrored'] += int(canon_mirrored)
        if len(canon_flipped) or len(flipped) or deg or op or canon_mirrored or whole_mirrored:
            bad.append(ci)
    return agg, bad


_WHOLE_ATLAS_DEFAULTS = {
    "zero_tol": 1e-12, "area_tol": 1e-12, "eps": 1e-12,
    "include_pairs": True, "max_pairs": 200000, "zero_tol_rel": None,
    "groups": None, "scan": None,
}
_WHOLE_ATLAS_LEGACY_KEYS = (
    "zero_tol", "area_tol", "eps", "include_pairs", "max_pairs",
    "zero_tol_rel", "groups", "scan",
)
normalize_whole_atlas_audit_params = _uv_params.make_param_normalizer(
    _WHOLE_ATLAS_DEFAULTS, "whole_atlas_audit")


class _WholeAtlasState:
    @classmethod
    def from_call(cls, mesh, legacy, options):
        params = options.pop("params", None)
        cfg = normalize_whole_atlas_audit_params(params, **options)
        if len(legacy) > len(_WHOLE_ATLAS_LEGACY_KEYS):
            raise TypeError('whole_atlas_audit() takes at most %d positional config arguments' % len(_WHOLE_ATLAS_LEGACY_KEYS))
        for key in _WHOLE_ATLAS_LEGACY_KEYS[:len(legacy)]:
            if key in options or (params is not None and hasattr(params, "keys") and key in params):
                raise TypeError("whole_atlas_audit() got multiple values for argument '%s'" % key)
        for key, value in zip(_WHOLE_ATLAS_LEGACY_KEYS, legacy):
            cfg[key] = value
        return cls(mesh, cfg)

    def __init__(self, mesh, cfg):
        self.V, self.VT, self.F, self.FT = mesh
        self.cfg = cfg

    def _resolve_scan(self, groups, area_tol):
        cfg = self.cfg
        max_pairs = cfg["max_pairs"]
        eps = cfg["eps"]
        scan = cfg["scan"]
        truncated = True
        tris = None
        exact_scan = False
        if scan is not None:
            if scan.get('exact', False):
                # 双门槛一次扫描得到的 area_tol 结果（可能已截断）：直接采用，不再重扫。
                tris = scan['tris']
                pairs = scan['pairs']
                parea = float(scan.get('pair_area', 0.0))
                truncated = bool(scan.get('truncated', len(pairs) >= int(max_pairs)))
                exact_scan = True
            elif not scan.get('truncated', True):
                # 复用外部按更小 scan_tol 扫出的全图对：> area_tol 的子集与单独按 area_tol 扫描
                # 的对集合同序（重叠面积 > area_tol 的三角自身面积必 > area_tol，不会被 scan_tol 漏掉）。
                tris = scan['tris']
                pairs = [p for p in scan['pairs'] if p[2] > area_tol]
                parea = float(sum(p[2] for p in pairs))
                truncated = False
            elif scan.get('tris') is not None:
                # scan 截断时仍需按 area_tol 重扫，但三角记录可直接复用 scan 的低门槛 tris：
                # find_overlaps 内部按 0.5*|area2| > area_tol 过滤，与 _tri_records(min_area2=2*area_tol)
                # 的合格子集及相对顺序完全一致（省一次全图 _tri_records）。
                tris = scan['tris']
        if truncated and not exact_scan:
            if tris is None:
                tris = _tri_records(self.VT, self.F, self.FT, groups, min_area2=2.0 * area_tol)
            pairs, parea, _by = inj.find_overlaps(tris, area_tol=area_tol, eps=eps, max_pairs=max_pairs)
            truncated = len(pairs) >= int(max_pairs)
        return tris, pairs, parea, truncated

    def _aggregate(self, groups, scan_data):
        area_tol, tris, pairs, truncated = scan_data
        cfg = self.cfg
        per_chart_pairs = collections.Counter()
        if not truncated:
            for a, b, _ar in pairs:
                ga, gb = tris[a]['gi'], tris[b]['gi']
                if ga == gb:
                    per_chart_pairs[ga] += 1
        agg = collections.Counter(); bad = []
        fast_done = False
        if not truncated:
            _fast = _whole_chart_aggregate(
                self.VT, self.F, self.FT, groups, zero_tol=cfg["zero_tol"],
                zero_tol_rel=cfg["zero_tol_rel"], per_chart_pairs=per_chart_pairs)
            if _fast is not None:
                agg, bad = _fast
                fast_done = True
        if not fast_done:
            for ci, faces in enumerate(groups):
                if not truncated:
                    r = inj.audit_faces(
                        self.V, self.VT, self.F, self.FT, faces, zero_tol=cfg["zero_tol"],
                        area_tol=area_tol, eps=cfg["eps"], include_pairs=False,
                        zero_tol_rel=cfg["zero_tol_rel"], compute_overlaps=False)
                    r['overlap_pairs'] = int(per_chart_pairs.get(ci, 0))
                else:
                    r = inj.audit_faces(
                        self.V, self.VT, self.F, self.FT, faces, zero_tol=cfg["zero_tol"],
                        area_tol=area_tol, eps=cfg["eps"], include_pairs=cfg["include_pairs"],
                        zero_tol_rel=cfg["zero_tol_rel"])
                for k in ('canonical_flipped_faces', 'flipped_faces', 'degenerate_triangles',
                          'overlap_pairs', 'canonical_whole_island_mirrored'):
                    agg[k] += int(r[k])
                if not exact_legal(r):
                    bad.append(ci)
        return agg, bad

    def run(self):
        cfg = self.cfg
        V, VT, F, FT = self.V, self.VT, self.F, self.FT
        groups = cfg["groups"]
        if groups is None:
            groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
        area_tol = float(cfg["area_tol"])
        tris, pairs, parea, truncated = self._resolve_scan(groups, area_tol)
        agg, bad = self._aggregate(groups, (area_tol, tris, pairs, truncated))
        cross = sum(1 for a, b, _ar in pairs if tris[a]['gi'] != tris[b]['gi'])
        # triangles 口径：参与 area_tol 扫描的三角数（|area2| > 2·area_tol）；scan 复用时 tris 门槛更低，需过滤计数
        scan = cfg["scan"]
        ntri = len(tris) if not (scan is not None and tris is scan['tris']) else \
            sum(1 for t in tris
                if abs(t['a2'] if 'a2' in t else inj._tri_area2(t['pts'])) > 2.0 * area_tol)
        return dict(charts=len(groups), faces=len(F), triangles=int(ntri), within=dict(agg),
                    bad_charts=len(bad), whole_pairs=len(pairs), cross_chart_pairs=cross,
                    whole_area=float(parea), audit_legal=(len(bad) == 0 and len(pairs) == 0))


def whole_atlas_audit(V, VT, F, FT, *legacy, **options):
    """逐 chart 精确合法性聚合 + 全图精确重叠（跨 chart 也计入）。

    性能：全图 find_overlaps 本来就把 chart 内/跨 chart 的对都扫出来了（未截断时是全集），
    因此先扫全图、再按 chart 回填 overlap_pairs，逐 chart 调 audit_faces(compute_overlaps=False)；
    省掉 N_chart 次逐 chart sweep-line（春琉 2,611 chart 实测 whole_atlas_audit 9.3s → ~1/3）。
    全图扫描被 max_pairs 截断时回退旧的逐 chart 精确扫描，保证 bad_charts 口径不因截断变松。
    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    state = _WholeAtlasState.from_call((V, VT, F, FT), legacy, options)
    return state.run()

def find_zero_area_triangles(V, F, area_tol=1e-14):
    """扇形三角化全部面，返回三维面积 <= area_tol 的三角面顶点索引列表 [[i,j,k], ...]。"""
    V = np.asarray(V, float)
    out = []
    for fi in range(len(F)):
        f = [int(x) for x in F[fi]]
        if len(f) < 3:
            continue
        p0 = V[f[0]]
        for k in range(1, len(f) - 1):
            a = 0.5 * float(np.linalg.norm(np.cross(V[f[k]] - p0, V[f[k + 1]] - p0)))
            if a <= area_tol:
                out.append([f[0], f[k], f[k + 1]])
    return out


def append_zero_area_triangles(V, VT, F, FT, ref_V, triangles):
    """把三维零面积三角面从参考网格补入当前图集（独立 V + 全 0 UV 占位，后续由 fill 分配）。"""
    if not triangles:
        return V, VT, F, FT
    V2 = np.asarray(V, float)
    VT2 = np.asarray(VT, float)
    F2 = [list(map(int, row)) for row in F]
    FT2 = [list(map(int, row)) for row in FT]
    R = np.asarray(ref_V, float)
    for tri in triangles:
        start_v = len(V2)
        V2 = np.vstack([V2, R[[int(x) for x in tri]]])
        start_t = len(VT2)
        VT2 = np.vstack([VT2, np.zeros((3, 2), float)])
        F2.append([start_v, start_v + 1, start_v + 2])
        FT2.append([start_t, start_t + 1, start_t + 2])
    return V2, VT2, np.array(F2, dtype=object), np.array(FT2, dtype=object)


def write_uv_obj(path, V, VT, F, FT, attrs=None):
    """按 OBJ v/vt/f 写出带 UV 的三角/多边形网格（VT 用 12 位小数避免微小 chart 舍入引入重叠）。

    attrs 为不可变值对象 core.mesh_io.ObjAttributes，携带：
      - normals + face_normals（逐面角 0-based vn 索引，每面全有或全无；缺角时整面写 v/vt）；
      - metadata（mtllib 行 + ObjFaceState 逐面 o/g/usemtl/s 状态）。
    attrs=None 或为空时输出只含 v/vt/f（格式与原版逐字节一致）。
    """
    if attrs is not None and not isinstance(attrs, ObjAttributes):
        raise TypeError("attrs 必须为 ObjAttributes 或 None")
    normals = attrs.normals if attrs is not None and attrs.has_normals else ()
    face_normals = attrs.face_normals if attrs is not None and attrs.has_normals else ()
    meta = attrs.metadata if attrs is not None and attrs.has_metadata else None
    if attrs is not None and attrs.has_normals:
        if len(face_normals) != len(F):
            raise ValueError("face_normals 面数与 F 不一致")
        for fi in range(len(F)):
            if len(face_normals[fi]) != len(F[fi]):
                raise ValueError("face_normals 面角数与 F 不一致: face %d" % fi)
    face_states = None
    if meta is not None:
        if not isinstance(meta, ObjMetadata):
            raise TypeError("attrs.metadata 必须为 ObjMetadata")
        if meta.face_states:
            if len(meta.face_states) != len(F):
                raise ValueError("metadata.face_states 面数与 F 不一致")
            for fi, st in enumerate(meta.face_states):
                if not isinstance(st, ObjFaceState):
                    raise TypeError("metadata.face_states 项必须为 ObjFaceState: face %d" % fi)
            face_states = meta.face_states
    with open(path, 'w', encoding='utf-8') as fh:
        if meta is not None:
            for line in meta.mtllibs:
                s = str(line).strip()
                if s:
                    fh.write(s + "\n")
        for p in V:
            fh.write('v %.8f %.8f %.8f\n' % tuple(p[:3]))
        for t in VT:
            fh.write('vt %.12f %.12f\n' % tuple(t[:2]))
        if normals:
            for n in normals:
                fh.write('vn %.8f %.8f %.8f\n' % tuple(n[:3]))
        prev_meta = (None, None, None, None)
        for fi in range(len(F)):
            if face_states is not None:
                st = (face_states[fi].o, face_states[fi].g,
                      face_states[fi].usemtl, face_states[fi].s)
                for k in range(4):
                    if st[k] is not None and st[k] != prev_meta[k]:
                        fh.write(str(st[k]).strip() + "\n")
                prev_meta = st
            vs = [int(v) + 1 for v in F[fi]]
            ts = [int(t) + 1 for t in FT[fi]]
            if not face_normals:
                toks = ['%d/%d' % (vs[j], ts[j]) for j in range(len(vs))]
            else:
                ns = face_normals[fi]
                if any(ni is None for ni in ns):
                    # 面内必须保持一致：缺任一角法线时整面写 v/vt，不写非法混合三元组。
                    toks = ['%d/%d' % (vs[j], ts[j]) for j in range(len(vs))]
                else:
                    toks = ['%d/%d/%d' % (vs[j], ts[j], int(ns[j]) + 1)
                            for j in range(len(vs))]
            fh.write('f ' + ' '.join(toks) + '\n')


def _load_geometry_for_align(src_path):
    verts, _vts, _vns, faces = load_obj_vtn(str(src_path))
    V = np.array(verts, dtype=float) if verts else np.empty((0, 3), dtype=float)
    F = (np.array([[int(v) for v in fv] for fv, _ft, _fn in faces], dtype=object)
         if faces else np.empty((0,), dtype=object))
    return V, F


def write_uv_obj_preserving(src_path, path, V, VT, F, FT, src_V=None, src_F=None):
    """统一写出入口：几何/面序兼容源 OBJ 时自动保留 vn 与材质/分组/平滑组元数据。

    返回 {"normals_preserved": bool, "metadata_preserved": bool}；源属性无法安全对应时回退为无属性。
    """
    if src_V is None or src_F is None:
        V0, F0 = _load_geometry_for_align(src_path)
        src_V = V0 if src_V is None else src_V
        src_F = F0 if src_F is None else src_F
    attrs = align_obj_attributes(str(src_path), src_V, src_F, V, F)
    write_uv_obj(path, V, VT, F, FT, attrs=attrs)
    return {"normals_preserved": bool(attrs is not None and attrs.has_normals),
            "metadata_preserved": bool(attrs is not None and attrs.has_metadata)}


def _same_geometry(V, VT, F, FT, V2, VT2, F2, FT2):
    """落盘回读后的四个几何数组是否与内存逐值相同（用于 roundtrip_audit 的无损快路径）。

    用 tolist() 走 C 级列表比较（46k 面逐元素 Python 循环实测 0.12s → 0.03s）；
    F/FT 元素不是普通列表时回退逐面比较。NaN 比较为不等 → 返回 False 走全量审计，偏安全。
    """
    if (len(F) != len(F2)) or (len(FT) != len(FT2)):
        return False
    V = np.asarray(V); VT = np.asarray(VT); V2 = np.asarray(V2); VT2 = np.asarray(VT2)
    if VT.shape != VT2.shape or V.shape != V2.shape:
        return False
    if V.tolist() != V2.tolist() or VT.tolist() != VT2.tolist():
        return False
    try:
        if F.tolist() != F2.tolist():
            return False
        if FT.tolist() != FT2.tolist():
            return False
        return True
    except Exception:
        pass
    for a, b in zip(F, F2):
        if [int(x) for x in a] != [int(x) for x in b]:
            return False
    for a, b in zip(FT, FT2):
        if [int(x) for x in a] != [int(x) for x in b]:
            return False
    return True


def _within_degenerate(whole):
    """whole_atlas_audit 结果的 within 退化三角数；空图集 within 为空字典时返回 0。"""
    within = whole.get('within')
    if not isinstance(within, dict):
        return 0
    return int(within.get('degenerate_triangles', 0))


_ROUNDTRIP_DEFAULTS = {
    "zero_tol": 1e-12, "area_tol": 1e-12, "eps": 1e-12,
    "include_pairs": True, "max_pairs": 200000, "margin_mult": 4.0,
    "tmp_path": None, "mem": None, "groups": None,
}
_ROUNDTRIP_LEGACY_KEYS = (
    "zero_tol", "area_tol", "eps", "include_pairs", "max_pairs",
    "margin_mult", "tmp_path", "mem", "groups",
)
normalize_roundtrip_audit_params = _uv_params.make_param_normalizer(
    _ROUNDTRIP_DEFAULTS, "roundtrip_audit")


class _RoundtripAuditState:
    @classmethod
    def from_call(cls, mesh, legacy, options):
        params = options.pop("params", None)
        cfg = normalize_roundtrip_audit_params(params, **options)
        if len(legacy) > len(_ROUNDTRIP_LEGACY_KEYS):
            raise TypeError('roundtrip_audit() takes at most %d positional config arguments' % len(_ROUNDTRIP_LEGACY_KEYS))
        for key in _ROUNDTRIP_LEGACY_KEYS[:len(legacy)]:
            if key in options or (params is not None and hasattr(params, "keys") and key in params):
                raise TypeError("roundtrip_audit() got multiple values for argument '%s'" % key)
        for key, value in zip(_ROUNDTRIP_LEGACY_KEYS, legacy):
            cfg[key] = value
        return cls(mesh, cfg)

    def __init__(self, mesh, cfg):
        self.V, self.VT, self.F, self.FT = mesh
        self.cfg = cfg

    def _memory_audit(self):
        mem = self.cfg["mem"]
        if mem is not None:
            return mem
        cfg = self.cfg
        return whole_atlas_audit(
            self.V, self.VT, self.F, self.FT, zero_tol=cfg["zero_tol"],
            area_tol=cfg["area_tol"], eps=cfg["eps"], include_pairs=cfg["include_pairs"],
            max_pairs=cfg["max_pairs"], groups=cfg["groups"])

    def _reload_audit(self, mem):
        import os
        import tempfile
        from core import uv_semantic_core as core
        cfg = self.cfg
        tmp_path = cfg["tmp_path"]
        created = tmp_path is None
        if created:
            fd, tmp_path = tempfile.mkstemp(suffix='.obj', prefix='uv_roundtrip_')
            os.close(fd)
        try:
            write_uv_obj(tmp_path, self.V, self.VT, self.F, self.FT)
            V2, VT2, F2, FT2 = core.load_obj(tmp_path)
            if _same_geometry(self.V, self.VT, self.F, self.FT, V2, VT2, F2, FT2):
                # 落盘回读逐值无损（坐标在 8/12 位小数内可精确表示）：回读审计与内存审计是
                # 同一输入上的同一个纯函数 → 直接复用 mem，不必再跑一遍全图 whole_atlas_audit。
                rel = mem
            else:
                rel = whole_atlas_audit(
                    V2, VT2, F2, FT2, zero_tol=cfg["zero_tol"], area_tol=cfg["area_tol"],
                    eps=cfg["eps"], include_pairs=cfg["include_pairs"],
                    max_pairs=cfg["max_pairs"], groups=cfg["groups"])
        finally:
            if created and os.path.exists(tmp_path):
                os.remove(tmp_path)
        return rel

    def _area_stats(self):
        F, FT, VT = self.F, self.FT, self.VT
        if (len(F) > 0 and all(len(FT[i]) == 3 and len(F[i]) == 3 for i in range(len(F)))):
            _idx = np.asarray(FT.tolist(), dtype=np.int64)
            _P = np.asarray(VT, float)[_idx]
            a2 = np.abs((_P[:, 1, 0] - _P[:, 0, 0]) * (_P[:, 2, 1] - _P[:, 0, 1])
                        - (_P[:, 1, 1] - _P[:, 0, 1]) * (_P[:, 2, 0] - _P[:, 0, 0]))
        else:
            tris = inj.triangle_faces(VT, F, FT)
            a2 = np.array([abs(t['area2']) for t in tris], float) if tris else np.zeros(0)
        thr = float(self.cfg["margin_mult"]) * float(self.cfg["area_tol"])
        crit = int((a2 <= thr).sum()) if len(a2) else 0
        return a2, crit

    def run(self):
        mem = self._memory_audit()
        rel = self._reload_audit(mem)
        a2, crit = self._area_stats()
        # 注意：whole_atlas_audit 的结论在 audit_legal 键（exact_legal 判的是单 chart audit_faces 的扁平键，
        # 对 whole_atlas_audit 的嵌套返回永远读到缺省 0，不能拿来判整图）。
        mem_legal = bool(mem['audit_legal']); rel_legal = bool(rel['audit_legal'])
        return dict(
            in_memory_legal=mem_legal,
            reload_legal=rel_legal,
            legal_stable=bool(mem_legal == rel_legal),
            bad_charts_in_memory=int(mem['bad_charts']),
            bad_charts_reload=int(rel['bad_charts']),
            degenerate_in_memory=_within_degenerate(mem),
            degenerate_reload=_within_degenerate(rel),
            whole_pairs_reload=int(rel['whole_pairs']),
            min_abs_area2=float(a2.min()) if len(a2) else None,
            critical_triangles=crit,
        )


def roundtrip_audit(V, VT, F, FT, *legacy, **options):
    """落盘回读复算守卫（artifact → reload 可复现性）：内存精确审计 vs write_uv_obj(12 位)→load_obj 重读审计。

    为什么需要：1e-6 网格上的 UV，最小非零 |area2| 恰是 1e-12 = 绝对退化阈值，内存略高于阈值判合法，
    写 12 位小数落盘舍入后个别三角会翻成退化（实测蛋糕 final：bad_charts 0 → 4）；离阈值只有 ~1.2 倍的
    “刀锋三角”同样不可靠。本函数一次给出三件事：
      - in_memory_legal / reload_legal / legal_stable（两者是否一致）；
      - bad_charts_in_memory / bad_charts_reload、degenerate_in_memory / degenerate_reload、whole_pairs_reload；
      - min_abs_area2 与 critical_triangles（0 < |area2| <= margin_mult*area_tol 的刀锋三角数，含已退化）。
    不修改输入；临时 OBJ 用完即删（或写到 tmp_path）。
    mem：调用方已用同一组 (V,VT,F,FT,zero_tol,area_tol,eps,include_pairs,max_pairs) 算好的
    whole_atlas_audit 结果；传入则复用，省掉一次内存全图重扫（结果逐键一致）。
    无损快路径：write_uv_obj 的 8/12 位小数写出再读回若使四个几何数组逐值相同（大多数管线产物
    坐标本就在 12 位小数内），回读审计与内存审计是同一输入上的同一纯函数 → 直接复用 mem，
    不再重跑回读 whole_atlas_audit（结果逐键一致；有舍入差时自动回退全量重扫）。
    返回 dict(...) 键由 uv_terms.API_KEYS['roundtrip_audit'] 登记。
    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    return _RoundtripAuditState.from_call((V, VT, F, FT), legacy, options).run()

_LEGALIZE_ATLAS_DEFAULTS = {
    "ref_V": None, "ref_F": None, "padding": 2, "resolution": 2048,
    "brute_force": True, "rotate_charts": False, "rotate_charts_to_axis": False,
    "zero3_area_tol": 1e-14, "fill_grid_res": 2048, "fill_pad_px": 2,
    "tri_half": 0.0009, "tri_h": 0.0018, "max_iters": 30, "include_pairs": True,
    "repair_greedy_max_faces": 256, "merge_same_parent_charts": False,
    "merge_check_cross_overlap": False, "merge_thresholds": None,
    "merge_max_merges": None, "merge_verbose": False,
}


normalize_legalize_atlas_params = _uv_params.make_param_normalizer(
    _LEGALIZE_ATLAS_DEFAULTS, "legalize_atlas_pipeline")


def legalize_atlas_pipeline(V, VT, F, FT, params=None, **overrides):
    """端到端 UV 合法化/重排料编排（不绑定任何资产路径）。

    输入为已有 UV 候选图集（三角/多边形均可，内部需为三角化面；候选可由 G2/旧 xatlas/Blender 产出），
    可选 ref_V/ref_F 为原始白模，用于补回三维零面积三角面（受 zero3_area_tol 控制）。
    merge_same_parent_charts=True 时在修复与 xatlas 重排之间调用 uv_merge_engine，把同一原始 chart 拆出的
    相邻合法子片按质量门合并回去（merge_check_cross_overlap/merge_thresholds/merge_max_merges 透传）。
    params 可传配置映射，关键字覆盖项仍兼容旧调用（由 normalize_legalize_atlas_params 统一校验）。
    返回 dict(V, VT, F, FT, log)；log 字段兼容蛋糕店员报告结构，便于跨资产复用。
    """
    cfg = normalize_legalize_atlas_params(params, **overrides)
    (ref_V, ref_F, padding, resolution, brute_force, rotate_charts,
     rotate_charts_to_axis, zero3_area_tol, fill_grid_res, fill_pad_px,
     tri_half, tri_h, max_iters, include_pairs, repair_greedy_max_faces,
     merge_same_parent_charts, merge_check_cross_overlap, merge_thresholds,
     merge_max_merges, merge_verbose) = (cfg[k] for k in _LEGALIZE_ATLAS_DEFAULTS)
    base_F, base_V = len(F), len(V)
    zero3 = find_zero_area_triangles(ref_V, ref_F, area_tol=zero3_area_tol) if (ref_V is not None and ref_F is not None) else []
    log = dict(base=dict(F=base_F, V=base_V, zero3_faces_in_white=len(zero3)))

    # 0) 入口契约：裸 xatlas 等候选常把整 chart 在 bbox 内镜像（整岛 signed area 为负）。
    #    必须在 repair 前整体回正，否则逐面负面积会被当成单面非法拆成大量碎片。
    _pre_groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    VT, _pre_mirrored = canonicalize_whole_negative_charts(V, VT, F, FT, groups=_pre_groups)
    log['pre_canonicalize'] = dict(mirrored_charts=len(_pre_mirrored))

    # 1) exact audit + fast whole-atlas repair (spatial PCA split for large illegal charts,
    #    positive-area fix for negative/degenerate single faces); align V/VT for xatlas.
    if merge_same_parent_charts:
        VT_rep, FT_rep, rep, face_parent = repair_illegal_charts(
            V, VT, F, FT, greedy_max_faces=repair_greedy_max_faces, return_lineage=True)
    else:
        VT_rep, FT_rep, rep = repair_illegal_charts(V, VT, F, FT,
                                                    greedy_max_faces=repair_greedy_max_faces)
    log['repair'] = rep
    log['legalize'] = dict(charts_in=rep['charts_in'], good=rep['charts_in'] - rep['bad_in'],
                           bad_parents=rep['bad_in'], bad_faces=rep['bad_faces_in'],
                           subcharts=rep['subcharts'], charts_after_split=rep['charts_out'],
                           split=rep['split'])
    if merge_same_parent_charts:
        from tools.uv import uv_merge_engine as _merge_engine
        _groups = inj.chart_groups_from_corners(F, FT_rep, list(range(len(F))))
        _parents = _merge_engine.chart_parents_from_lineage(_groups, face_parent)
        VT_rep, FT_rep, _groups_m, _mlog = _merge_engine.merge_atlas_charts(
            V, VT_rep, F, FT_rep, groups=_groups, parents=_parents,
            thresholds=merge_thresholds, check_cross_overlap=merge_check_cross_overlap,
            max_merges=merge_max_merges, verbose=merge_verbose)
        log['merge'] = dict(merges=_mlog['merges'], attempts=_mlog['attempts'],
                            rejects=_mlog['rejects'], by_reject=_mlog['by_reject'],
                            before_charts=_mlog['before_charts'],
                            after_charts=_mlog['after_charts'],
                            elapsed_s=_mlog['elapsed_s'])
        log['legalize']['charts_after_merge'] = _mlog['after_charts']
    V, VT, F, FT = align_vertices_by_vt(V, VT_rep, F, FT_rep)

    # 2) seam-split V/VT so packer sees independent charts
    chart_faces = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    Vn, VTn, Fn, FTn, _fcid = split_charts_to_seams(V, VT, F, FT, chart_faces)
    log['prepack'] = dict(V=len(Vn), VT=len(VTn),
                          charts=len(inj.chart_groups_from_corners(Fn, FTn, list(range(len(Fn))))))

    # 3) xatlas native pack existing UVs (no re-unwrap)
    pk = xatlas_pack_existing(Vn, VTn, Fn, FTn, padding=padding, resolution=resolution,
                              brute_force=brute_force, rotate_charts=rotate_charts,
                              rotate_charts_to_axis=rotate_charts_to_axis)
    V2, VT2, F2, FT2 = pk['V'], pk['VT'], pk['F'], pk['FT']
    log['xatlas_pack'] = pk['meta']

    # 4) whole-negative charts mirrored by xatlas -> mirror back inside own bbox
    VT2, mirrored = canonicalize_whole_negative_charts(V2, VT2, F2, FT2)
    log['mirrored_charts'] = len(mirrored)

    # 5) residual cross-chart overlaps -> lossless relocate first, shrink only if needed
    VT2, fixes = relocate_cross_uv_overlaps(V2, VT2, F2, FT2, grid_res=resolution, pad_px=padding,
                                            max_iters=max_iters)
    log['cross_overlap_fixes'] = dict(n=len(fixes),
                                      actions=dict(collections.Counter(f.get('action', 'shrink') for f in fixes)),
                                      factors=dict(collections.Counter(str(round(f['factor'], 3)) for f in fixes)),
                                      detail=fixes)

    # 6) append missing 3D zero-area faces, then fill all zero-UV faces into free gaps / strip fallback
    if zero3:
        V2, VT2, F2, FT2 = append_zero_area_triangles(V2, VT2, F2, FT2, ref_V, zero3)
    dropped = find_zero_uv_faces(VT2, F2, FT2)
    try:
        VT2, FT2, fillmeta = fill_zero_uv_faces_free(
            VT2, F2, FT2, dropped, grid_res=fill_grid_res, pad_px=fill_pad_px,
            tri_half=tri_half, tri_h=tri_h)
    except Exception as e:
        log['fill_free_error'] = '%s: %s' % (type(e).__name__, e)
        VT2, FT2, fillmeta = fill_zero_uv_faces(VT2, F2, FT2, dropped, reserve_w=0.014, pad=0.0008,
                                                tri_half=tri_half, tri_h=tri_h)
    log['fill'] = dict(dropped_and_zero3=len(dropped), zero3_appended=len(zero3), **fillmeta)
    FT2 = np.array([list(map(int, row)) for row in FT2], dtype=object)

    # 7) final exact audit (whole atlas, cross-chart included)
    R = whole_atlas_audit(V2, VT2, F2, FT2, include_pairs=include_pairs)
    log['final_audit'] = R
    log['geometry'] = dict(F=len(F2), base_F=base_F, zero3_appended=len(zero3),
                           V=len(V2), VT=len(VT2))
    return dict(V=V2, VT=VT2, F=F2, FT=FT2, log=log)
