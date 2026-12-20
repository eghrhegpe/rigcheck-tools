# -*- coding: utf-8 -*-
"""core/uv_density_layout.py — chart 栅格掩膜、密度标定与区域权重原语。

供 `tools/uv/uv_global_pack.py` 的全局排料/搜索侧复用；只依赖 numpy、PIL（惰性）
与 core 内单源模块，不包含全局排料状态或入口编排。
"""
from __future__ import annotations

import math
import numpy as np

from core import uv_injectivity as inj
from core import uv_params as _uv_params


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
