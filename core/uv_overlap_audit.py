# -*- coding: utf-8 -*-
"""UV 整图重叠与回读审计：精确重叠扫描、灰区审计、whole atlas 聚合与 roundtrip 校验。

从 core.uv_legalize 拆出；公共入口由 core.uv_legalize 门面重导出。"""
import collections
import numpy as np
from core.uv_legalize_compat import facade as _facade

from core import uv_injectivity as inj
from core import uv_params as _uv_params


exact_legal = inj.exact_legal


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
        max_pairs = _facade()._REPAIR_CROSS_PAIR_LIMIT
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


normalize_whole_atlas_audit_params = _uv_params.make_param_normalizer(
    _WHOLE_ATLAS_DEFAULTS, "whole_atlas_audit")


class _WholeAtlasState:
    @classmethod
    def from_call(cls, mesh, params, options):
        cfg = normalize_whole_atlas_audit_params(params, **options)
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
            _fast = _facade()._whole_chart_aggregate(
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


def whole_atlas_audit(V, VT, F, FT, **options):
    """逐 chart 精确合法性聚合 + 全图精确重叠（跨 chart 也计入）。

    性能：全图 find_overlaps 本来就把 chart 内/跨 chart 的对都扫出来了（未截断时是全集），
    因此先扫全图、再按 chart 回填 overlap_pairs，逐 chart 调 audit_faces(compute_overlaps=False)；
    省掉 N_chart 次逐 chart sweep-line（春琉 2,611 chart 实测 whole_atlas_audit 9.3s → ~1/3）。
    全图扫描被 max_pairs 截断时回退旧的逐 chart 精确扫描，保证 bad_charts 口径不因截断变松。
    可选配置通过 params 映射或关键字覆盖传入。
    """
    params = options.pop("params", None)
    state = _WholeAtlasState.from_call((V, VT, F, FT), params, options)
    return state.run()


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


normalize_roundtrip_audit_params = _uv_params.make_param_normalizer(
    _ROUNDTRIP_DEFAULTS, "roundtrip_audit")


class _RoundtripAuditState:
    @classmethod
    def from_call(cls, mesh, params, options):
        cfg = normalize_roundtrip_audit_params(params, **options)
        return cls(mesh, cfg)

    def __init__(self, mesh, cfg):
        self.V, self.VT, self.F, self.FT = mesh
        self.cfg = cfg

    def _memory_audit(self):
        mem = self.cfg["mem"]
        if mem is not None:
            return mem
        cfg = self.cfg
        return _facade().whole_atlas_audit(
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
            _facade().write_uv_obj(tmp_path, self.V, self.VT, self.F, self.FT)
            V2, VT2, F2, FT2 = core.load_obj(tmp_path)
            if _facade()._same_geometry(self.V, self.VT, self.F, self.FT, V2, VT2, F2, FT2):
                # 落盘回读逐值无损（坐标在 8/12 位小数内可精确表示）：回读审计与内存审计是
                # 同一输入上的同一个纯函数 → 直接复用 mem，不必再跑一遍全图 whole_atlas_audit。
                rel = mem
            else:
                rel = _facade().whole_atlas_audit(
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


def roundtrip_audit(V, VT, F, FT, **options):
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
    可选配置通过 params 映射或关键字覆盖传入。
    """
    params = options.pop("params", None)
    return _RoundtripAuditState.from_call((V, VT, F, FT), params, options).run()
