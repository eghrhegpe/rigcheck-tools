# -*- coding: utf-8 -*-
"""uv_global_pack.py — 零缩放全局刚体重排（平移 + 可选 90° 倍数旋转，FFT 掩膜无重叠排料）。

来源：莲 v29 `pack_global_zero.py` / `pack_v29_global.py`，去掉全部资产路径与 frozen/rep 业务标签，
只保留通用原语：每个 chart 保持 1:1 尺度（默认零缩放；可选 0.97^n 回退并记录 shrink_count），
冻结 chart 只允许平移，其余 chart 允许 0/90/180/270° 旋转；按包围盒面积降序排料；
栅格化 chart 掩膜并膨胀 padding 像素，用 FFT 卷积在空闲掩膜中找所有合法左上角，再选质心最接近目标的位置。
另提供 calibrate_chart_density：排料前按 chart 做均匀缩放，把跨 chart 的 3D/UV 面积密度标定一致
（不改变 3D 与 chart 内形状），避免混合尺度图集直接零缩放排料后纹素密度/畸变尾部失控。
"""
import math
import time

import numpy as np

from core import uv_injectivity as inj
from tools.uv import uv_params as _uv_params


def _chart_payload(VT, F, FT, faces):
    faces = sorted(int(x) for x in faces)
    nodes = sorted({int(t) for fi in faces for t in FT[fi]})
    nm = {v: i for i, v in enumerate(nodes)}
    VTl = np.asarray(VT, float)[nodes].copy()
    FTl = [[nm[int(t)] for t in FT[fi]] for fi in faces]
    return nodes, VTl, FTl


def _chart_centroid(VTl, FTl):
    """UV 面积加权的 chart 质心（退化时回退节点均值）。"""
    sx = 0.0; sy = 0.0; sw = 0.0
    for ft in FTl:
        pts = VTl[[int(t) for t in ft]]
        for k in range(1, len(pts) - 1):
            p0, p1, p2 = pts[0], pts[k], pts[k + 1]
            a = 0.5 * abs((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0]))
            if a > 0:
                sx += a * (p0[0] + p1[0] + p2[0]) / 3.0
                sy += a * (p0[1] + p1[1] + p2[1]) / 3.0
                sw += a
    if sw > 1e-18:
        return np.array([sx / sw, sy / sw], float)
    return VTl.mean(0)


def _render_chart_mask(pts, FTl, P):
    """把局部 UV（已旋转/减 bmin）栅格化为 W×H bool 掩膜；返回 (mask,W,H,bmin)。"""
    from PIL import Image, ImageDraw
    bmin = pts.min(0); bmax = pts.max(0)
    W = max(1, int(math.ceil((bmax[0] - bmin[0]) * P)) + 1)
    H = max(1, int(math.ceil((bmax[1] - bmin[1]) * P)) + 1)
    im = Image.new('L', (W, H), 0); dr = ImageDraw.Draw(im)
    for ft in FTl:
        poly = [((float(pts[int(t), 0] - bmin[0]) * P), (float(pts[int(t), 1] - bmin[1]) * P)) for t in ft]
        if len(poly) >= 3:
            dr.polygon(poly, fill=1)
            # 同时描边：亚像素细条/微小三角若面积不足一个像素，polygon 填充可能整个丢失，
            # 只靠“空掩膜兜底”会给出一个与真实几何错位 1px 的点，排料后与邻居重叠。
            dr.line(list(poly) + [poly[0]], fill=1, width=1)
    mask = np.array(im) > 0
    if not mask.any():
        cy = min(H - 1, max(0, int((bmax[1] - bmin[1]) * P / 2)))
        cx = min(W - 1, max(0, int((bmax[0] - bmin[0]) * P / 2)))
        mask[cy, cx] = True
    return mask, W, H, bmin


def _rot_matrix(angle_deg):
    th = math.radians(float(angle_deg))
    ca, sa = math.cos(th), math.sin(th)
    return np.array([[ca, -sa], [sa, ca]], float)


_CALIBRATE_DEFAULTS = {
    "groups": None, "target_uvarea": None, "density_weights": None,
    "guard_legal": False, "guard_canvas": False, "area_tol": 1e-12,
    "canvas_limit": 0.95, "guard_safety": 1.05,
}
_CALIBRATE_LEGACY_KEYS = (
    "groups", "target_uvarea", "density_weights", "guard_legal",
    "guard_canvas", "area_tol", "canvas_limit", "guard_safety",
)
normalize_calibrate_chart_density_params = _uv_params.make_param_normalizer(
    _CALIBRATE_DEFAULTS, "calibrate_chart_density")


class _DensityCalibrationState:
    def __init__(self, mesh, cfg):
        V, VT, F, FT = mesh
        self.V = V
        self.VT = np.asarray(VT, float)
        self.F = F
        self.FT = FT
        self.cfg = cfg

    def _prepare_request(self):
        groups = self.cfg["groups"]
        if groups is None:
            groups = inj.chart_groups_from_corners(self.F, self.FT, list(range(len(self.F))))
        groups = [sorted(int(x) for x in gr) for gr in groups]
        all_assigned = sorted(fi for gr in groups for fi in gr)
        if all_assigned != list(range(len(self.F))):
            raise ValueError('groups must partition all faces exactly once')
        target_uvarea = self.cfg["target_uvarea"]
        if target_uvarea is not None and float(target_uvarea) <= 0:
            raise ValueError('target_uvarea must be > 0')
        nch = len(groups)
        weights = _normalize_density_weights(nch, self.cfg["density_weights"])
        self.groups = groups
        self.nch = nch
        self.weights = weights
        self.target_uvarea = target_uvarea

    def _collect_chart_metrics(self):
        VT, F, FT = self.VT, self.F, self.FT
        payloads = []
        area3s = []
        uvareas = []
        amins = []      # 每 chart 最小 |signed area2|（三角形扇形）
        maxdims = []    # 每 chart UV bbox 长边
        for ci, faces in enumerate(self.groups):
            if not faces:
                raise ValueError('empty chart %d' % ci)
            nodes, VTl, FTl = _chart_payload(VT, F, FT, faces)
            a3 = 0.0
            auv = 0.0
            amin = None
            for fi in faces:
                row = [int(v) for v in F[fi]]
                ft = [int(t) for t in FT[fi]]
                p = [np.asarray(self.V[v], float) for v in row]
                uv = VT[[int(t) for t in ft]]
                for k in range(1, len(row) - 1):
                    a3 += 0.5 * float(np.linalg.norm(np.cross(p[k] - p[0], p[k + 1] - p[0])))
                    a2 = float((uv[k, 0] - uv[0, 0]) * (uv[k + 1, 1] - uv[0, 1])
                               - (uv[k, 1] - uv[0, 1]) * (uv[k + 1, 0] - uv[0, 0]))
                    auv += 0.5 * abs(a2)
                    amin = abs(a2) if amin is None else min(amin, abs(a2))
            payloads.append((nodes, VTl, FTl))
            area3s.append(a3)
            uvareas.append(auv)
            amins.append(float(amin if amin is not None else 0.0))
            md = float(np.max(np.ptp(VTl, axis=0))) if len(VTl) else 0.0
            maxdims.append(md)
        tot_a3 = float(sum(area3s))
        tot_uv = float(sum(uvareas))
        if tot_a3 <= 1e-18:
            raise ValueError('total 3D area is zero')
        if self.target_uvarea is None:
            if tot_uv <= 1e-18:
                raise ValueError('total UV area is zero')
            tgt_uv = tot_uv
        else:
            tgt_uv = float(self.target_uvarea)
        weighted_a3 = float(sum(area3s[i] / self.weights[i] for i in range(self.nch)))
        if weighted_a3 <= 1e-18:
            raise ValueError('weighted total 3D area is zero')
        self.payloads = payloads
        self.area3s = area3s
        self.uvareas = uvareas
        self.amins = amins
        self.maxdims = maxdims
        self.tot_a3 = tot_a3
        self.tot_uv = tot_uv
        self.target_density = weighted_a3 / tgt_uv

    def _apply_scales(self):
        VT, F, FT = self.VT, self.F, self.FT
        cfg = self.cfg
        T = self.target_density
        new_vt = []
        new_ft = [None] * len(F)
        scales = []
        dens_before = []
        dens_after = []
        target_densities = []
        degenerate = []
        scales_unguarded = []
        clamped = []
        clamp_reasons = {}
        for ci, (nodes, VTl, FTl) in enumerate(self.payloads):
            a3 = self.area3s[ci]
            auv = self.uvareas[ci]
            if a3 > 1e-18 and auv > 1e-18:
                r = a3 / auv
                td = T * self.weights[ci]
                s = math.sqrt(r / td)
                dens_before.append(float(r))
                dens_after.append(float(a3 / (auv * s * s)))
                target_densities.append(float(td))
            else:
                s = 1.0
                degenerate.append(ci)
                dens_before.append(None)
                dens_after.append(None)
                target_densities.append(None)
            s_raw = float(s)
            if (cfg["guard_legal"] or cfg["guard_canvas"]) and a3 > 1e-18 and auv > 1e-18:
                reason = None
                if cfg["guard_legal"] and self.amins[ci] > 0.0:
                    s_min = math.sqrt(float(cfg["area_tol"]) * (float(cfg["guard_safety"]) ** 2) / self.amins[ci])
                    if s < s_min:
                        s = s_min
                        reason = 'tolerance_floor'
                if cfg["guard_canvas"] and self.maxdims[ci] > 0.0:
                    s_cap = float(cfg["canvas_limit"]) / self.maxdims[ci]
                    if s > s_cap:
                        s = s_cap
                        reason = 'canvas_cap' if reason is None else 'unfixable'
                if s != s_raw:
                    clamped.append(ci)
                    clamp_reasons[ci] = reason or 'clamped'
                    dens_after[-1] = float(a3 / (auv * s * s))
            scales_unguarded.append(s_raw)
            scales.append(float(s))
            cent = VTl.mean(0)
            VTn = (VTl - cent) * s + cent
            base = len(new_vt)
            new_vt.extend(VTn.tolist())
            for li, fi in enumerate(self.groups[ci]):
                new_ft[fi] = [base + int(t) for t in FTl[li]]
        if any(row is None for row in new_ft):
            raise RuntimeError('internal error: some faces not written')
        uvarea_after = float(sum(self.uvareas[i] * scales[i] * scales[i] for i in range(len(self.groups))))
        return dict(VT=np.asarray(new_vt, float), FT=new_ft, groups=self.groups, scales=scales,
                    densities_before=dens_before, densities_after=dens_after,
                    target_density=float(T), target_densities=target_densities,
                    density_weights=self.weights, area3_total=self.tot_a3,
                    uvarea_before=self.tot_uv, uvarea_after=uvarea_after,
                    scales_unguarded=scales_unguarded, clamped_charts=clamped,
                    clamp_reasons={int(k): v for k, v in clamp_reasons.items()},
                    degenerate_charts=degenerate)

    def run(self):
        self._prepare_request()
        self._collect_chart_metrics()
        return self._apply_scales()


def calibrate_chart_density(V, VT, F, FT, *legacy, **options):
    """按 chart 做均匀缩放，把各 chart 的 3D 面积 / UV 面积密度标定到基础目标值 × 权重。

    用于把“各部件独立归一化/来源不同尺度”的 chart 喂给零缩放 `pack_charts_global` 之前，
    先消除跨 chart 纹素密度差；不改变 3D 几何，也不改变 chart 内相对形状与畸变。
    target_uvarea=None 时保持总 UV 面积不变；给定正数时把总 UV 面积统一缩放到该值。
    density_weights 可选：len==chart 数、每项 > 0 的有限相对密度权重；默认全 1（全图同密度）。
    图表 i 的最终密度 = target_density × density_weights[i]，基础 target_density 按
    Σ(area3_i / weight_i) / target_uvarea 求出，使非退化 chart 的总 UV 面积满足预算。
    每个 chart 围绕自身 UV 质心缩放，输出重建为 chart 独立 VT/FT；退化 chart（3D 或 UV
    面积为 0）保持 scale=1 并记入 degenerate_charts，其 target_densities 为 None。
    guard_legal：给每个 chart 的 scale 设下界 sqrt(area_tol*guard_safety^2 / min|area2|)，避免等比缩小把
    “刚好在绝对退化阈值之上”的微三角压到阈值以下（合法 chart 变非法）；guard_canvas：设上界
    canvas_limit / 该 chart UV bbox 长边，避免放大后 bbox 超画布。被钳制的 chart 记入
    clamped_charts / clamp_reasons（'tolerance_floor' | 'canvas_cap' | 'unfixable'）。
    两者默认 False，保持旧的纯密度归一语义。
    返回 dict(VT, FT, groups, scales, scales_unguarded, densities_before, densities_after, target_density,
              target_densities, density_weights, area3_total, uvarea_before, uvarea_after,
              degenerate_charts, clamped_charts, clamp_reasons)。
    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    params = options.pop("params", None)
    cfg = normalize_calibrate_chart_density_params(params, **options)
    if len(legacy) > len(_CALIBRATE_LEGACY_KEYS):
        raise TypeError('calibrate_chart_density() takes at most %d positional config arguments' % len(_CALIBRATE_LEGACY_KEYS))
    for key in _CALIBRATE_LEGACY_KEYS[:len(legacy)]:
        if key in options or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("calibrate_chart_density() got multiple values for argument '%s'" % key)
    for key, value in zip(_CALIBRATE_LEGACY_KEYS, legacy):
        cfg[key] = value
    return _DensityCalibrationState((V, VT, F, FT), cfg).run()


def _normalize_density_weights(nch, density_weights=None):
    if density_weights is None:
        return [1.0] * int(nch)
    weights = [float(w) for w in density_weights]
    if len(weights) != int(nch):
        raise ValueError('density_weights length must equal groups length')
    if any((not math.isfinite(w)) or w <= 0 for w in weights):
        raise ValueError('density_weights must be finite and > 0')
    return weights


def select_faces_in_bbox(V, F, bbox_min=None, bbox_max=None, tol=1e-12):
    """返回质心落在闭区间 [bbox_min, bbox_max] 内的面索引（通用区域选择辅助）。

    bbox_min / bbox_max 为长度 3 的 xyz 坐标或 None（表示该侧不设限）。
    区域掩膜也可由调用方直接提供（材质、骨骼权重、语义标签、UV 范围等），本函数只是
    一个与资产无关的 3D 空间选择原语，方便生成“脸/手/印花”等优先区域的面集合。
    """
    V = np.asarray(V, float)
    if bbox_min is None:
        lo = np.full(3, -np.inf, float)
    else:
        lo = np.asarray(bbox_min, float)
        if lo.shape != (3,):
            raise ValueError('bbox_min must have length 3')
    if bbox_max is None:
        hi = np.full(3, np.inf, float)
    else:
        hi = np.asarray(bbox_max, float)
        if hi.shape != (3,):
            raise ValueError('bbox_max must have length 3')
    if np.any(lo > hi + float(tol)):
        raise ValueError('bbox_min must be <= bbox_max')
    out = []
    for fi, row in enumerate(F):
        c = V[[int(v) for v in row]].mean(0)
        if np.all(c >= lo - float(tol)) and np.all(c <= hi + float(tol)):
            out.append(int(fi))
    return out


def density_weights_from_regions(F, FT=None, groups=None, regions=None,
                                 default_weight=1.0, aggregate='max'):
    """把面/顶点/权重区域映射为 chart 级 density_weights（供 calibrate/search 使用）。

    参数：
      F, FT：网格面；groups 省略时用 FT 的 UV 角点连通自动分 chart。
      regions：列表，每项为 dict(name=可选, weight=必填 >0, faces=可选, vertices=可选,
               face_weights=可选)。
        - faces：面索引序列，或长度 == len(F) 的布尔掩膜；
        - vertices：3D 顶点索引序列，面只要含任一顶点即命中（便于直接喂骨骼/顶点组区域）；
        - face_weights：长度 == len(F) 的列表或 {face_idx: weight} 字典，直接给面加权。
        同一个面被多个区域命中时按 max 合并（优先级不叠加）；区域 weight 必须显式给且 >0。
      default_weight：未命中任何区域的面权重（有限且 >0）。
      aggregate：'max'（默认，chart 含任一高优先级面则整 chart 取最高权重）或
                 'mean'（chart 内各面权重算术平均）。
    返回 dict(weights=长度==chart 数的列表, face_weights, region_hits, charts,
              aggregate, default_weight)。chart 内缩放仍是单一均匀尺度；若需要拆开同一
    chart 内不同区域，应先用 repair/split 拆 chart 再映射。
    """
    if aggregate not in ('max', 'mean'):
        raise ValueError("aggregate must be 'max' or 'mean'")
    default_weight = float(default_weight)
    if (not math.isfinite(default_weight)) or default_weight <= 0:
        raise ValueError('default_weight must be finite and > 0')
    F = np.asarray(F, dtype=object)
    nf = len(F)
    if nf == 0:
        raise ValueError('F must be non-empty')
    if groups is None:
        if FT is None:
            raise ValueError('groups or FT is required')
        groups = inj.chart_groups_from_corners(F, [list(r) for r in FT], list(range(nf)))
    groups = [sorted(int(x) for x in gr) for gr in groups]
    all_assigned = sorted(fi for gr in groups for fi in gr)
    if all_assigned != list(range(nf)):
        raise ValueError('groups must partition all faces exactly once')
    max_v = max(max(int(v) for v in row) for row in F)
    fw = [default_weight] * nf
    hits = {}
    if regions is None:
        regions = []
    if not isinstance(regions, (list, tuple)):
        raise ValueError('regions must be a list of region dicts')
    for ri, reg in enumerate(regions):
        if not isinstance(reg, dict):
            raise ValueError('region %d must be a dict' % ri)
        if 'weight' not in reg:
            raise ValueError('region %d missing weight' % ri)
        w = float(reg['weight'])
        if (not math.isfinite(w)) or w <= 0:
            raise ValueError('region %d weight must be finite and > 0' % ri)
        name = str(reg.get('name', 'region_%d' % ri))
        chosen = set()
        has_source = False
        if 'faces' in reg and reg['faces'] is not None:
            has_source = True
            faces_in = reg['faces']
            arr = list(faces_in)
            if len(arr) > 0 and all(isinstance(x, (bool, np.bool_)) for x in arr):
                if len(arr) != nf:
                    raise ValueError('region %s faces mask length must equal len(F)' % name)
                chosen.update(i for i, flag in enumerate(arr) if bool(flag))
            else:
                for x in arr:
                    fi = int(x)
                    if fi < 0 or fi >= nf:
                        raise ValueError('region %s face index out of range: %d' % (name, fi))
                    chosen.add(fi)
        if 'vertices' in reg and reg['vertices'] is not None:
            has_source = True
            vs = set()
            for x in reg['vertices']:
                vi = int(x)
                if vi < 0 or vi > max_v:
                    raise ValueError('region %s vertex index out of range: %d' % (name, vi))
                vs.add(vi)
            for fi, row in enumerate(F):
                if any(int(v) in vs for v in row):
                    chosen.add(int(fi))
        if chosen:
            for fi in chosen:
                if w > fw[fi]:
                    fw[fi] = w
        if 'face_weights' in reg and reg['face_weights'] is not None:
            has_source = True
            fwi = reg['face_weights']
            if isinstance(fwi, dict):
                items = fwi.items()
                for fi, wi in items:
                    fi = int(fi)
                    if fi < 0 or fi >= nf:
                        raise ValueError('region %s face_weights index out of range: %d' % (name, fi))
                    wi = float(wi)
                    if (not math.isfinite(wi)) or wi <= 0:
                        raise ValueError('region %s face weight must be finite and > 0' % name)
                    if wi > fw[fi]:
                        fw[fi] = wi
            else:
                arrw = list(fwi)
                if len(arrw) != nf:
                    raise ValueError('region %s face_weights length must equal len(F)' % name)
                for fi, wi in enumerate(arrw):
                    wi = float(wi)
                    if (not math.isfinite(wi)) or wi <= 0:
                        raise ValueError('region %s face weight must be finite and > 0' % name)
                    if wi > fw[fi]:
                        fw[fi] = wi
        if not has_source:
            raise ValueError('region %s must specify faces, vertices or face_weights' % name)
        hits[name] = len(chosen) if chosen else (len(reg['face_weights']) if reg.get('face_weights') is not None else 0)
    weights = []
    for gr in groups:
        vals = [fw[fi] for fi in gr]
        weights.append(float(max(vals) if aggregate == 'max' else sum(vals) / len(vals)))
    return dict(weights=weights, face_weights=fw, region_hits=hits, charts=len(groups),
                aggregate=aggregate, default_weight=default_weight)


_ESTIMATE_PACK_DEFAULTS = {
    "groups": None, "resolution": 1024, "padding": 1, "margin": 1,
    "density_weights": None, "target_fill": 0.88, "low_fill": 0.30,
    "min_target": 0.02, "max_target": 0.92,
}
normalize_estimate_pack_params = _uv_params.make_param_normalizer(
    _ESTIMATE_PACK_DEFAULTS, "estimate_pack_target_range")


def _validate_estimate_pack_config(cfg):
    """校验估计参数并归一化为 (N, P, padding, target_fill, low_fill, min/max target)。"""
    N = int(cfg["resolution"]); P = N - 1
    if N < 7:
        raise ValueError('resolution too small')
    padding = cfg["padding"]; margin = cfg["margin"]
    if padding < 0 or margin < 0:
        raise ValueError('padding/margin must be >= 0')
    target_fill = float(cfg["target_fill"]); low_fill = float(cfg["low_fill"])
    min_target = float(cfg["min_target"]); max_target = float(cfg["max_target"])
    if not (0 < low_fill < target_fill < 1):
        raise ValueError('require 0 < low_fill < target_fill < 1')
    if not (0 < min_target < max_target <= 1):
        raise ValueError('require 0 < min_target < max_target <= 1')
    return N, P, padding, target_fill, low_fill, min_target, max_target


def _estimate_pack_mask_stats(cal, F, P, pp, struct):
    """逐 chart 统计未膨胀/膨胀掩膜像素、外接框面积与退化 chart 数。"""
    from scipy.ndimage import binary_dilation
    mask0 = 0; maskd_sum = 0; bbox_sum = 0.0; skipped = 0
    for ci, faces in enumerate(cal['groups']):
        nodes, VTl, FTl = _chart_payload(cal['VT'], F, cal['FT'], faces)
        rng = VTl.max(0) - VTl.min(0)
        bbox_sum += float(rng[0] * rng[1])
        # 退化 chart 在 calibrate 中保持原尺度，其掩膜不参与目标区间估计（但会单独计入 details）
        if cal['target_densities'][ci] is None:
            skipped += 1
            continue
        mask, W, H, bmin = _render_chart_mask(VTl, FTl, P)
        mask0 += int(mask.sum())
        if struct is not None:
            mp = np.zeros((H + 2 * pp, W + 2 * pp), bool)
            mp[pp:pp + H, pp:pp + W] = mask
            maskd = binary_dilation(mp, structure=struct)
        else:
            maskd = mask
        maskd_sum += int(maskd.sum())
    return mask0, maskd_sum, bbox_sum, skipped


def _solve_estimate_fill(A, B, fill, min_target, max_target):
    """解 occ(t)=fill（occ=A*(t/t_ref)+B*sqrt(t/t_ref)，t_ref=0.5）并夹到目标区间。"""
    fill = float(fill)
    if A <= 1e-15:
        z = fill / B if B > 1e-15 else 0.0
    else:
        z = (-B + math.sqrt(B * B + 4.0 * A * fill)) / (2.0 * A)
    t = 0.5 * z * z
    return float(min(max_target, max(min_target, t)))


def estimate_pack_target_range(V, VT, F, FT, params=None, **overrides):
    """按 chart 数 / 外接框密度 / 掩膜膨胀开销估计可排 target_uvarea 搜索区间。

    做法：把输入按密度标定到参考总 UV 面积 0.5，逐 chart 用与 pack_charts_global 相同的
    PIL 掩膜栅格化与 padding 方形膨胀统计像素；将占用率建模为 occ(t)=A*(t/0.5)+B*sqrt(t/0.5)
    （A 为未膨胀掩膜面积占比，B 为膨胀附加面积），分别求 occ=target_fill / low_fill 对应的 t。
    返回 dict(low, high, target_fill, low_fill, details)，details 含 charts、退化 chart 数、
    外接框密度 bbox_density、参考面积掩膜占比与膨胀后占比。该区间只是 pack 搜索的起点/下界，
    search_pack_target_uvarea 仍必须用真实排料和精确审计判断每次尝试是否可行。
    params 可传配置映射，关键字覆盖项兼容旧调用（由 normalize_estimate_pack_params 校验）。
    """
    cfg = normalize_estimate_pack_params(params, **overrides)
    N, P, padding, target_fill, low_fill, min_target, max_target = _validate_estimate_pack_config(cfg)
    pp = int(padding); t_ref = 0.5
    cal = calibrate_chart_density(V, VT, F, FT, groups=cfg["groups"],
                                  target_uvarea=t_ref, density_weights=cfg["density_weights"])
    groups2 = cal['groups']; weights = cal['density_weights']
    struct = np.ones((2 * pp + 1, 2 * pp + 1), bool) if padding > 0 else None
    mask0, maskd_sum, bbox_sum, skipped = _estimate_pack_mask_stats(cal, F, P, pp, struct)
    cells = float(N * N)
    A = mask0 / cells
    B = max(0.0, (maskd_sum - mask0) / cells)
    if A <= 1e-12 and B <= 1e-12:
        raise ValueError('all charts are degenerate; cannot estimate pack target range')
    high = _solve_estimate_fill(A, B, target_fill, min_target, max_target)
    low = _solve_estimate_fill(A, B, low_fill, min_target, max_target)
    if low >= high:
        high = min(max_target, max(high, low * 1.15))
        if low >= high:
            low = high * 0.75
    details = dict(
        charts=len(groups2), skipped_degenerate=int(skipped),
        resolution=N, padding=int(padding), margin=int(cfg["margin"]),
        uvarea_ref=t_ref, bbox_area_at_ref=float(bbox_sum),
        bbox_density=float(bbox_sum / t_ref) if t_ref > 0 else None,
        mask_frac_ref=float(A), dilated_frac_ref=float((mask0 + maskd_sum - mask0) / cells),
        mask0_cells=int(mask0), maskd_cells=int(maskd_sum),
        full_mask_frac_at_ref=float(mask0 / cells),
        dilation_ratio=float(maskd_sum / max(mask0, 1)),
        density_weights_min=float(min(weights)) if weights else None,
        density_weights_max=float(max(weights)) if weights else None)
    return dict(low=float(low), high=float(high), target_fill=target_fill,
                low_fill=low_fill, details=details)

_SEARCH_PACK_DEFAULTS = {
    "groups": None, "low": None, "high": None, "candidates": None, "steps": 4,
    "density_weights": None, "audit": True, "pack_kwargs": None, "calibrate_kwargs": None,
    "verbose": False, "auto_range": False, "descend_factor": 0.9, "max_descend": 8,
}
normalize_search_pack_params = _uv_params.make_param_normalizer(
    _SEARCH_PACK_DEFAULTS, "search_pack_target_uvarea")


def _prepare_search_targets(V, VT, F, FT, cfg):
    """校验输入并生成搜索区间/候选列表；返回 (cand, auto_mode, lo, hi, estimate)。"""
    estimate = None
    auto_mode = False
    if cfg["candidates"] is not None:
        cand = [float(t) for t in cfg["candidates"]]
        if not cand or any((not math.isfinite(t)) or t <= 0 for t in cand):
            raise ValueError('candidates must be non-empty positive finite numbers')
        return sorted(set(cand)), auto_mode, None, None, estimate
    low, high, steps = cfg["low"], cfg["high"], cfg["steps"]
    if low is None and high is None:
        if not cfg["auto_range"]:
            raise ValueError('either candidates or both low/high must be given')
        pk_preview = dict(cfg["pack_kwargs"] or {})
        estimate = estimate_pack_target_range(
            V, VT, F, FT, groups=cfg["groups"],
            resolution=pk_preview.get('resolution', 1024),
            padding=pk_preview.get('padding', 1),
            margin=pk_preview.get('margin', 1),
            density_weights=cfg["density_weights"])
        lo, hi = float(estimate['low']), float(estimate['high'])
        if float(cfg["descend_factor"]) <= 0 or float(cfg["descend_factor"]) >= 1:
            raise ValueError('descend_factor must be in (0, 1)')
        if int(cfg["max_descend"]) < 0:
            raise ValueError('max_descend must be >= 0')
        if int(steps) < 0:
            raise ValueError('steps must be >= 0')
        return None, True, lo, hi, estimate
    if low is None or high is None:
        raise ValueError('either candidates or both low/high must be given')
    lo, hi = float(low), float(high)
    if (not math.isfinite(lo)) or (not math.isfinite(hi)) or lo <= 0 or hi <= lo:
        raise ValueError('require 0 < low < high finite')
    if int(steps) < 0:
        raise ValueError('steps must be >= 0')
    return None, False, lo, hi, estimate


def _attempt_pack_target(ctx, t):
    """单次 target_uvarea 尝试：标定密度 → 全局排料 → 可选整图精确审计。"""
    t0 = time.time()
    rec = dict(target_uvarea=float(t), ok=False, reason=None)
    try:
        cal = calibrate_chart_density(ctx["V"], ctx["VT"], ctx["F"], ctx["FT"],
                                      groups=ctx["groups"], target_uvarea=float(t), **ctx["cal_kw"])
        pk = pack_charts_global(cal['VT'], ctx["F"], cal['FT'], groups=cal['groups'], **ctx["pk_kw"])
    except RuntimeError as e:
        rec.update(reason='pack_failed', error=str(e), elapsed_s=round(time.time() - t0, 2))
        return rec, None, None, None
    audit_res = None
    if ctx["audit"]:
        audit_res = ctx["LG"].whole_atlas_audit(ctx["V"], pk['VT'], ctx["F"], pk['FT'])
        if not audit_res.get('audit_legal'):
            rec.update(reason='audit_failed', audit=audit_res,
                       elapsed_s=round(time.time() - t0, 2))
            return rec, cal, pk, audit_res
    rec.update(ok=True, reason='ok', stats=pk.get('stats'), audit=audit_res,
               elapsed_s=round(time.time() - t0, 2))
    return rec, cal, pk, audit_res


def _record_target_attempt(attempts, rec, t, verbose, prefix):
    attempts.append(rec)
    if verbose:
        print('  %s %.6f: %s%s' % (prefix, t, rec['ok'],
                                   '' if rec['ok'] else ' (%s)' % rec['reason']), flush=True)


def _search_candidate_targets(ctx, cand, verbose):
    attempts = []
    best = None
    for t in cand:
        rec, cal, pk, aud = _attempt_pack_target(ctx, t)
        _record_target_attempt(attempts, rec, t, verbose, 'target')
        if rec['ok']:
            best = (rec, cal, pk, aud)
    return attempts, best


def _search_auto_range_targets(ctx, lo, hi, estimate, cfg):
    verbose = cfg["verbose"]
    attempts = []
    tried = []
    t = hi
    prev_failed = None
    success = None
    for k in range(int(cfg["max_descend"]) + 1):
        if k == 0:
            t_try = hi
        else:
            t_try = max(lo, t * float(cfg["descend_factor"]))
        if tried and abs(t_try - tried[-1]) < 1e-12:
            break
        tried.append(t_try)
        rec, cal, pk, aud = _attempt_pack_target(ctx, t_try)
        _record_target_attempt(attempts, rec, t_try, verbose, 'auto target')
        if rec['ok']:
            success = (rec, cal, pk, aud)
            break
        prev_failed = float(t_try)
        if t_try <= lo + 1e-12:
            break
        t = t_try
    if success is None and (not tried or abs(tried[-1] - lo) > 1e-12):
        rec, cal, pk, aud = _attempt_pack_target(ctx, lo)
        _record_target_attempt(attempts, rec, lo, verbose, 'auto target')
        if rec['ok']:
            success = (rec, cal, pk, aud)
        else:
            prev_failed = float(lo)
    if success is None:
        raise RuntimeError('auto pack target search failed even at low=%.6f (estimate=%s): attempts=%s'
                           % (lo, estimate, attempts))
    best = success
    lo_ok = float(success[0]['target_uvarea'])
    hi_fail = prev_failed if prev_failed is not None else lo_ok
    for _ in range(int(cfg["steps"])):
        if hi_fail <= lo_ok + 1e-12:
            break
        mid = 0.5 * (lo_ok + hi_fail)
        rec_m, cal_m, pk_m, aud_m = _attempt_pack_target(ctx, mid)
        _record_target_attempt(attempts, rec_m, mid, verbose, 'auto refine')
        if rec_m['ok']:
            best = (rec_m, cal_m, pk_m, aud_m)
            lo_ok = mid
        else:
            hi_fail = mid
    return attempts, best


def _search_binary_targets(ctx, lo, hi, cfg):
    verbose = cfg["verbose"]
    attempts = []
    rec, cal, pk, aud = _attempt_pack_target(ctx, hi)
    _record_target_attempt(attempts, rec, hi, verbose, 'target')
    if rec['ok']:
        best = (rec, cal, pk, aud)
        lo = hi
    else:
        rec_lo, cal_lo, pk_lo, aud_lo = _attempt_pack_target(ctx, lo)
        _record_target_attempt(attempts, rec_lo, lo, verbose, 'target')
        if not rec_lo['ok']:
            raise RuntimeError('pack target search failed even at low=%.6f: %s' % (lo, attempts))
        best = (rec_lo, cal_lo, pk_lo, aud_lo)
        for _ in range(int(cfg["steps"])):
            mid = 0.5 * (lo + hi)
            rec_m, cal_m, pk_m, aud_m = _attempt_pack_target(ctx, mid)
            _record_target_attempt(attempts, rec_m, mid, verbose, 'target')
            if rec_m['ok']:
                best = (rec_m, cal_m, pk_m, aud_m)
                lo = mid
            else:
                hi = mid
    return attempts, best


def search_pack_target_uvarea(V, VT, F, FT, params=None, **overrides):
    """自动搜索可排下的最大总 UV 面积 target_uvarea（标定 → 零缩放排料 → 可选全图审计）。

    两种模式：
    - candidates 给定：按数值升序逐一尝试（不假设单调），返回全部尝试中最大成功目标；
    - 否则给定 low/high：先试 high，成功即返回；否则要求 low 成功，再在其间二分 steps 次。
    每次尝试调用 calibrate_chart_density(target_uvarea=t, density_weights=...) →
    pack_charts_global(..., **pack_kwargs)；audit=True 时再用 uv_legalize.whole_atlas_audit
    做全图精确审计并要求 audit_legal=False 的尝试判失败（避免栅格碰撞近似放行）。
    可用 pack_kwargs 传 resolution/padding/margin/rotate_flags/allow_shrink/...；若把
    rotate_flags 全设 False 即得到“仅允许 0°、零缩放”的最大可排面积。
    auto_range=True 且 candidates/low/high 均未给时：先由 estimate_pack_target_range 按
    chart 数/外接框密度/掩膜膨胀估计 [low, high]，从 high 起按 descend_factor 逐步下探
    （最多 max_descend 次）到 low，首次成功后在其与上一个失败目标之间二分 steps 次精修；
    下探到 low 仍失败则抛 RuntimeError（含全部 attempts，资产侧据此明确回退，不沿用旧常量）。
    返回 dict(target_uvarea, calibrated, packed, audit, attempts, elapsed_s, auto_range)；
    无可行目标时抛 RuntimeError（含每次尝试摘要）。
    params 可传配置映射，关键字覆盖项兼容旧调用（由 normalize_search_pack_params 校验）。
    """
    cfg = normalize_search_pack_params(params, **overrides)
    cand, auto_mode, lo, hi, estimate = _prepare_search_targets(V, VT, F, FT, cfg)
    pk_kw = dict(cfg["pack_kwargs"] or {})
    cal_kw = dict(cfg["calibrate_kwargs"] or {})
    if cfg["density_weights"] is not None:
        cal_kw['density_weights'] = cfg["density_weights"]
    LG = None
    if cfg["audit"]:
        from tools.uv import uv_legalize as LG
    ctx = dict(V=V, VT=VT, F=F, FT=FT, groups=cfg["groups"], cal_kw=cal_kw, pk_kw=pk_kw,
               audit=bool(cfg["audit"]), LG=LG)
    t_all = time.time()
    if cand is not None:
        attempts, best = _search_candidate_targets(ctx, cand, cfg["verbose"])
    elif auto_mode:
        attempts, best = _search_auto_range_targets(ctx, lo, hi, estimate, cfg)
    else:
        attempts, best = _search_binary_targets(ctx, lo, hi, cfg)
    if best is None:
        raise RuntimeError('no packable target_uvarea found: %s' % attempts)
    rec, cal, pk, aud = best
    return dict(target_uvarea=float(rec['target_uvarea']), calibrated=cal, packed=pk,
                audit=aud, attempts=attempts, elapsed_s=round(time.time() - t_all, 2),
                auto_range=estimate)


def _valid_offsets(free_bool, maskd, backend='auto'):
    """返回有效左上角布尔矩阵 (N-Hd+1, N-Wd+1)：free 与 maskd 的互相关 >= maskd.sum()-0.5。

    优先用 OpenCV cv2.matchTemplate(TM_CCORR)（实测 1024² 画布上比 scipy.signal.fftconvolve
    快约 2–4×，且阈值相差 0.5 足以吸收 float32 累积误差，合法位置集合与 fftconvolve 等价）；
    cv2 不可用或 backend='scipy' 时回退 scipy.signal.fftconvolve。
    """
    total = float(maskd.sum())
    if backend not in ('auto', 'cv2', 'scipy'):
        raise ValueError('unknown match backend: %r' % (backend,))
    if backend in ('auto', 'cv2'):
        try:
            import cv2
        except Exception:
            if backend == 'cv2':
                raise
        else:
            img = np.ascontiguousarray(free_bool, dtype=np.float32)
            ker = np.ascontiguousarray(maskd, dtype=np.float32)
            res = cv2.matchTemplate(img, ker, cv2.TM_CCORR)
            return res >= (total - 0.5)
    from scipy.signal import fftconvolve
    conv = fftconvolve(free_bool.astype(np.float32), maskd[::-1, ::-1].astype(np.float32), mode='valid')
    return conv >= (total - 0.5)


_PACK_GLOBAL_DEFAULTS = {
    "groups": None, "resolution": 1024, "padding": 1, "margin": 1,
    "targets": None, "rotate_flags": None, "allow_shrink": False,
    "shrink_trials": 24, "max_candidates": 20000, "verbose": False,
    "match_backend": 'auto',
}
_PACK_GLOBAL_LEGACY_KEYS = (
    "groups", "resolution", "padding", "margin", "targets", "rotate_flags",
    "allow_shrink", "shrink_trials", "max_candidates", "verbose", "match_backend",
)
normalize_pack_charts_global_params = _uv_params.make_param_normalizer(
    _PACK_GLOBAL_DEFAULTS, "pack_charts_global")


class _GlobalPackState:
    def __init__(self, mesh, cfg):
        VT, F, FT = mesh
        self.t0 = time.time()
        self.F = F
        self.FT = FT
        self.cfg = cfg
        self.VT_in = VT

    def _prepare(self):
        cfg = self.cfg
        t0 = time.time()
        N = int(cfg["resolution"]); P = N - 1
        if N < 7:
            raise ValueError('resolution too small')
        padding = cfg["padding"]; margin = cfg["margin"]
        if padding < 0 or margin < 0:
            raise ValueError('padding/margin must be >= 0')
        VT = np.asarray(self.VT_in, float)
        F, FT = self.F, self.FT
        groups = cfg["groups"]
        if groups is None:
            groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
        groups = [sorted(int(x) for x in gr) for gr in groups]
        all_assigned = sorted(fi for gr in groups for fi in gr)
        if all_assigned != list(range(len(F))):
            raise ValueError('groups must partition all faces exactly once')
        nch = len(groups)
        targets = cfg["targets"]
        if targets is not None and len(targets) != nch:
            raise ValueError('targets length must equal groups length')
        rotate_flags = cfg["rotate_flags"]
        if rotate_flags is None:
            rotate_flags = [True] * nch
        if len(rotate_flags) != nch:
            raise ValueError('rotate_flags length must equal groups length')

        payload = []
        for ci, faces in enumerate(groups):
            nodes, VTl, FTl = _chart_payload(VT, F, FT, faces)
            if not nodes:
                raise ValueError('empty chart %d' % ci)
            rng = VTl.max(0) - VTl.min(0)
            cent = _chart_centroid(VTl, FTl)
            tgt = (0.5, 0.5) if targets is None else (float(targets[ci][0]), float(targets[ci][1]))
            payload.append(dict(cid=ci, faces=faces, nodes=nodes, VT=VTl, FT=FTl,
                                area=float(rng[0] * rng[1]), centroid=cent,
                                target=np.array(tgt, float) * P,
                                rotate_allowed=bool(rotate_flags[ci])))
        self.t0 = t0
        self.N = N
        self.P = P
        self.padding = padding
        self.margin = margin
        self.groups = groups
        self.nch = nch
        self.payload = payload
        self.order = sorted(range(nch), key=lambda i: (-payload[i]['area'], payload[i]['cid']))

    def _place_chart(self, c):
        cfg = self.cfg
        N, P = self.N, self.P
        padding, margin = self.padding, self.margin
        placed = None
        angs = [0] if not c['rotate_allowed'] else [0, 90, 180, 270]
        scales = [1.0] if not cfg["allow_shrink"] else [0.97 ** t for t in range(int(cfg["shrink_trials"]) + 1)]
        for scale in scales:
            for ang in angs:
                R = _rot_matrix(ang)
                pts_abs = c['VT'] @ R.T
                bmin0 = pts_abs.min(0)
                # 缩放围绕局部原点（减 bmin 后缩放），保持旋转后形状
                loc = (pts_abs - bmin0) * scale
                mask, W, H, bmin = _render_chart_mask(loc, c['FT'], P)
                if self.struct is not None:
                    # 先把 mask 放进四周各 padding 像素的 False 画布，再膨胀，得到真正向外扩 padding 的占据掩膜
                    pp = int(padding)
                    mp = np.zeros((H + 2 * pp, W + 2 * pp), bool)
                    mp[pp:pp + H, pp:pp + W] = mask
                    from scipy.ndimage import binary_dilation
                    maskd = binary_dilation(mp, structure=self.struct)
                else:
                    maskd = mask
                Hd, Wd = maskd.shape
                if Hd > N - 2 * margin or Wd > N - 2 * margin:
                    continue
                if maskd.sum() > int((~self.occ).sum()):
                    continue
                valid = np.argwhere(_valid_offsets(~self.occ, maskd, backend=cfg["match_backend"]))
                if len(valid) == 0:
                    continue
                if margin > 0:
                    ok = ((valid[:, 0] >= margin) & (valid[:, 0] + Hd <= N - margin)
                          & (valid[:, 1] >= margin) & (valid[:, 1] + Wd <= N - margin))
                    valid = valid[ok]
                    if len(valid) == 0:
                        continue
                cand = valid
                if len(cand) > int(cfg["max_candidates"]):
                    sel = np.linspace(0, len(cand) - 1, int(cfg["max_candidates"])).astype(int)
                    cand = cand[sel]
                # 质心目标：局部旋转/缩放后质心像素
                cent_abs = c['centroid'] @ R.T
                cent_local_px = (cent_abs - bmin0) * scale * P
                cx_px = cand[:, 1] + padding + cent_local_px[0]
                cy_px = cand[:, 0] + padding + cent_local_px[1]
                d2 = (cx_px - c['target'][0]) ** 2 + (cy_px - c['target'][1]) ** 2
                best = int(np.argmin(d2))
                oy, ox = int(cand[best, 0]), int(cand[best, 1])
                self.occ[oy:oy + Hd, ox:ox + Wd] |= maskd
                offset = np.array([(ox + padding) / P, (oy + padding) / P], float)
                new_uv = loc + offset
                placed = dict(chart=int(c['cid']), scale=float(scale), angle_deg=int(ang),
                              offset=[float(offset[0]), float(offset[1])],
                              bbox_px=[int(ox + padding), int(oy + padding), int(W), int(H)],
                              centroid=[float(cx_px[best] / P), float(cy_px[best] / P)],
                              rotate_allowed=c['rotate_allowed'], new_uv=new_uv)
                break
            if placed is not None:
                break
        if placed is None:
            raise RuntimeError('global pack failed for chart %d (bbox %.4f×%.4f, scale trials=%d, rotations=%s)'
                               % (c['cid'], np.ptp(c['VT'][:, 0]), np.ptp(c['VT'][:, 1]),
                                  len(scales), angs))
        return placed

    def _pack_all(self):
        from scipy.ndimage import binary_dilation  # noqa: F401 (keeps import error timing same)
        N = self.N
        padding = self.padding
        self.occ = np.zeros((N, N), bool)
        self.placements_by_cid = {}
        self.struct = np.ones((2 * int(padding) + 1, 2 * int(padding) + 1), bool) if padding > 0 else None
        for idx in self.order:
            c = self.payload[idx]
            placed = self._place_chart(c)
            self.placements_by_cid[c['cid']] = placed
            if self.cfg["verbose"]:
                print('  placed chart %d: scale=%.3f ang=%d centroid=(%.3f,%.3f)'
                      % (c['cid'], placed['scale'], placed['angle_deg'],
                         placed['centroid'][0], placed['centroid'][1]),
                      flush=True)

    def _rebuild(self):
        F = self.F
        new_vt = []
        new_ft = [None] * len(F)
        for ci, c in enumerate(self.payload):
            pl = self.placements_by_cid[ci]
            base = len(new_vt)
            new_vt.extend(np.asarray(pl['new_uv'], float).tolist())
            for li, fi in enumerate(c['faces']):
                new_ft[fi] = [base + int(t) for t in c['FT'][li]]
        if any(row is None for row in new_ft):
            raise RuntimeError('internal error: some faces not written')
        placements = [self.placements_by_cid[i] for i in range(self.nch)]
        for pl in placements:
            pl.pop('new_uv', None)
        scales = [pl['scale'] for pl in placements]
        shrink_count = int(sum(1 for s in scales if s < 1.0 - 1e-12))
        stats = dict(resolution=self.N, padding=int(self.padding), margin=int(self.margin), charts=self.nch,
                     shrink_count=shrink_count, scale_all=(1.0 if shrink_count == 0 else float(min(scales))),
                     scale_min=float(min(scales)) if scales else 1.0,
                     scale_mean=float(np.mean(scales)) if scales else 1.0,
                     rotate_counts=dict((str(a), sum(1 for pl in placements if pl['angle_deg'] == a))
                                        for a in (0, 90, 180, 270)),
                     occupancy_dilated=float(self.occ.mean()), occupied_cells=int(self.occ.sum()),
                     new_vt=len(new_vt), elapsed_s=round(time.time() - self.t0, 2))
        return dict(VT=np.asarray(new_vt, float), FT=new_ft,
                    groups=[sorted(g) for g in self.groups], placements=placements, stats=stats)

    def run(self):
        self._prepare()
        self._pack_all()
        return self._rebuild()


def pack_charts_global(VT, F, FT, *legacy, **options):
    """零缩放全局刚体重排。

    参数：
      VT, F, FT：输入 UV 网格；groups 为 chart 面列表（省略时按 UV 角点连通自动分 chart）。
      resolution：栅格分辨率 N（UV [0,1] 映射到 0..N-1 像素）。
      padding：每个 chart 掩膜的方形膨胀像素半径（padding=1 等价于 3×3 膨胀）。
      margin：画布四周保留的空白像素。
      targets：可选 list[(u,v)]，每个 chart 目标质心（归一化 UV）；None 时全部朝画布中心。
      rotate_flags：可选 list[bool]，False 的 chart 冻结朝向只平移（angle=0）；默认全部允许 0/90/180/270°。
      allow_shrink：默认 False 严格零缩放；True 时若当前尺寸放不下，按 0.97^n 逐级缩小并记录 shrink_count。
      shrink_trials：缩小回退的最大尝试次数（不含 scale=1）。
      max_candidates：合法位置超过该数时均匀抽样，控制排序耗时且保持确定性。
      match_backend：'auto'（默认，有 cv2 时用 matchTemplate）| 'cv2' | 'scipy'（fftconvolve）。
    返回 dict(VT, FT, groups, placements, stats)；放不下时抛 RuntimeError。
    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    params = options.pop("params", None)
    cfg = normalize_pack_charts_global_params(params, **options)
    if len(legacy) > len(_PACK_GLOBAL_LEGACY_KEYS):
        raise TypeError('pack_charts_global() takes at most %d positional config arguments' % len(_PACK_GLOBAL_LEGACY_KEYS))
    for key in _PACK_GLOBAL_LEGACY_KEYS[:len(legacy)]:
        if key in options or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("pack_charts_global() got multiple values for argument '%s'" % key)
    for key, value in zip(_PACK_GLOBAL_LEGACY_KEYS, legacy):
        cfg[key] = value
    return _GlobalPackState((VT, F, FT), cfg).run()
