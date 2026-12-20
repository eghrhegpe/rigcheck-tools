# -*- coding: utf-8 -*-
"""UV chart 修复阶段：单面正面积修复、退化微三角外推、整图非法 chart 预修复。

从 core.uv_legalize 拆出；公共入口由 core.uv_legalize 门面重导出。"""
import math
import time
import numpy as np

from core import uv_geom as _geom
from core import uv_injectivity as inj
from core import uv_params as _uv_params
from core.uv_chart_partition import partition_chart_legal, partition_chart_spatial


exact_legal = inj.exact_legal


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


def nudge_degenerate_faces(V, VT, F, FT, faces, **options):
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
    可选配置通过 params 映射或关键字覆盖传入。
    """
    params = options.pop("params", None)
    cfg = normalize_nudge_degenerate_params(params, **options)
    return _NudgeState((V, VT, F, FT, faces), cfg).run()


_REPAIR_ILLEGAL_DEFAULTS = {
    "zero_tol": 1e-12, "area_tol": 1e-12, "eps": 1e-12,
    "greedy_max_faces": 256, "verbose": False, "return_lineage": False,
}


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


def repair_illegal_charts(V, VT, F, FT, **options):
    """整图预修复：把所有非法 chart 变成精确合法 chart，返回 (VTn, FTn, stats)。

    - 合法 chart 原样保留（UV 坐标/形状不变）；
    - 面数 <= greedy_max_faces 的非法 chart 用 partition_chart_legal 邻接贪心合并（保留更多相邻面、少拆片）；
      更大的 chart 用 partition_chart_spatial 按 PCA 主轴递归二分（避免 O(N²) 合并卡死）；greedy_max_faces=0 强制全空间切分；
    - 单面非法（负面积/UV 退化）用 make_positive_face_uv 修复，退化目标面积按全图 UV/3D 面积尺度估计；
    - 每个最终 chart 分配独立 VT id，使下游 seam-split/xatlas 识别为独立岛。
    输入 F 需为三角面；3D 几何 V/F 不变，仅 FT/VT 变化。
    return_lineage=True 时额外返回 face_parent 列表（每个输入面所属的原始输入 chart 序号），供后续同父 chart 合并。
    可选配置通过 params 映射或关键字覆盖传入。
    """
    params = options.pop("params", None)
    cfg = normalize_repair_illegal_params(params, **options)
    state = _RepairIllegalState((V, VT, F, FT), cfg)
    result = state.run()
    return result
