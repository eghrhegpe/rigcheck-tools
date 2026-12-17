# -*- coding: utf-8 -*-
"""uv_texel_metrics.py — 纹素可用性三层指标（面积密度 / Jacobian 最小方向密度 / 有效内部像素）。

口径：
- 3D 坐标按 OBJ 单位原样传入，`unit_to_mm` 默认 1000（米制白模）；UV 为 [0,1]。
- rho_area = R * sqrt(A_uv / A_3)（px/mm，局部面积等效密度）。
- rho_min = R * sigma_min(J)（px/mm，J = dUV/d(局部3D mm)），反映单向压缩/拉伸；
  sigma_min(J) 使用 2x2 奇异值（数值稳定，不依赖 det 符号）；退化三角跳过并计数。
- min_altitude：沿用既有 `min(2*A_uv/n_edges/L_edge)`（每个面按 1/n 面积分摊的等效高）；
  它是「最窄面边高」代理，不是 chart 物理有效宽度，报告中必须与 rho_min 分开。
- effective_interior_pixels：栅格化 chart 后做 pad_px 方形腐蚀，扣除边界/padding 的可绘制内部像素；
  栅格只用于像素预算/串色诊断，不参与合法性判定。
"""
import os as _os, sys as _sys
import numpy as np
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from uv import uv_semantic_core as core



def _require_uv(FT, faces):
    from uv.uv_injectivity import require_uv_corners
    require_uv_corners(FT, faces)


def _percentiles(vals, weights=None, qs=(5, 50, 95)):
    v = np.asarray(vals, float)
    if len(v) == 0:
        return {str(q): None for q in qs}
    if weights is None:
        return {str(q): float(np.percentile(v, q)) for q in qs}
    w = np.asarray(weights, float)
    ok = np.isfinite(v) & np.isfinite(w) & (w > 0)
    v = v[ok]; w = w[ok]
    if len(v) == 0:
        return {str(q): None for q in qs}
    o = np.argsort(v); cw = np.cumsum(w[o]) / w.sum()
    return {str(q): float(v[o][min(len(v)-1, np.searchsorted(cw, q/100.0))]) for q in qs}


def chart_texel_stats(V, VT, F, FT, faces, res=2048, unit_to_mm=1000.0):
    """单 chart 的 Jacobian 方向纹素密度、面积密度、最小边高与 2D 像素包围盒。"""
    faces = [int(x) for x in faces]
    _require_uv(FT, faces)
    rho_min = []  # px/mm
    rho_area = []
    w3 = []
    alt_px = []
    deg = 0
    uvarea = 0.0; area3 = 0.0
    scale = float(res) / float(unit_to_mm)
    for fi in faces:
        f = [int(x) for x in F[fi]]; ft = [int(x) for x in FT[fi]]
        p = [np.asarray(V[i], float) for i in f]
        uv = np.asarray(VT[[int(t) for t in ft]], float)
        a3 = 0.0; auv = 0.0
        for k in range(1, len(f)-1):
            a3 += 0.5 * np.linalg.norm(np.cross(p[k]-p[0], p[k+1]-p[0]))
            auv += 0.5 * abs((uv[k,0]-uv[0,0])*(uv[k+1,1]-uv[0,1])
                             - (uv[k+1,0]-uv[0,0])*(uv[k,1]-uv[0,1]))
        area3 += a3; uvarea += auv
        # 面级面积密度（与现有 chart_metrics_raw 同粒度）
        if a3 > 1e-16 and auv > 1e-16:
            rho_area.append(scale * np.sqrt(auv / a3))
            w3.append(a3)
        for k in range(1, len(f)-1):
            tri_auv = 0.5 * abs((uv[k,0]-uv[0,0])*(uv[k+1,1]-uv[0,1])
                                - (uv[k+1,0]-uv[0,0])*(uv[k,1]-uv[0,1]))
            if tri_auv <= 1e-16:
                deg += 1
        if auv > 1e-16:
            alts = []
            for k in range(len(f)):
                L = float(np.linalg.norm(uv[(k+1) % len(f)] - uv[k]))
                if L > 1e-12:
                    alts.append(2.0 * auv / len(f) / L)
            if alts:
                alt_px.append(res * min(alts))
    # rho_min 权重需要逐三角 3D 面积；单独重收集保证 p5/p50/p95 是 3D 面积加权
    rho_min = []; wmin = []
    for fi in faces:
        f = [int(x) for x in F[fi]]; ft = [int(x) for x in FT[fi]]
        p = [np.asarray(V[i], float) for i in f]
        uv = np.asarray(VT[[int(t) for t in ft]], float)
        for k in range(1, len(f)-1):
            tri_area = 0.5 * np.linalg.norm(np.cross(p[k]-p[0], p[k+1]-p[0]))
            tri_auv = 0.5 * abs((uv[k,0]-uv[0,0])*(uv[k+1,1]-uv[0,1])
                                - (uv[k+1,0]-uv[0,0])*(uv[k,1]-uv[0,1]))
            if tri_auv <= 1e-16:
                continue
            res_j, _area = core.triangle_uv_jacobian(p[0], p[k], p[k+1], uv[0], uv[k], uv[k+1])
            if res_j is None:
                continue
            J, _bx, _by = res_j
            sv = np.linalg.svd(J, compute_uv=False)
            rho_min.append(scale * float(sv[-1])); wmin.append(tri_area)
    return dict(area3=float(area3), uvarea=float(uvarea), degenerate_triangles=int(deg),
                rho_area_px_per_mm=_percentiles(rho_area, w3),
                rho_min_px_per_mm=_percentiles(rho_min, wmin),
                rho_min_min=float(min(rho_min)) if rho_min else None,
                min_altitude_px=_percentiles(alt_px, None))


def effective_interior_pixels(VT, F, FT, faces, res=2048, pad_px=1, chart_id=1):
    """栅格化单 chart 并腐蚀 pad_px；返回内部可绘制像素数/面积/占比。"""
    from PIL import Image, ImageDraw
    from scipy import ndimage
    faces = [int(x) for x in faces]
    _require_uv(FT, faces)
    allpts = []
    for fi in faces:
        uv = np.asarray(VT[[int(t) for t in FT[fi]]], float)
        allpts.append(uv)
    if not allpts:
        return dict(interior_px=0, filled_px=0, interior_uv_area=0.0, filled_uv_area=0.0, bbox_px=0)
    pts = np.concatenate(allpts, 0)
    x0, y0 = np.floor(pts.min(0) * res).astype(int) - 2
    x1, y1 = np.ceil(pts.max(0) * res).astype(int) + 3
    x0 = max(0, x0); y0 = max(0, y0); x1 = min(res, x1); y1 = min(res, y1)
    W = max(1, int(x1 - x0)); H = max(1, int(y1 - y0))
    img = Image.new('L', (W, H), 0); d = ImageDraw.Draw(img)
    for fi in faces:
        uv = np.asarray(VT[[int(t) for t in FT[fi]]], float)
        poly = [((float(u)*res - x0), (float(v)*res - y0)) for u, v in uv]
        d.polygon(poly, fill=1)
    fill = np.array(img) > 0
    # 用方形结构 element 做腐蚀（Chebyshev 半径 pad_px），并把 canvas 外视为不可用（边界自动扣）
    k = 2 * int(pad_px) + 1
    st = np.ones((k, k), bool)
    interior = ndimage.binary_erosion(fill, structure=st, border_value=0) if pad_px > 0 else fill
    filled_px = int(fill.sum()); interior_px = int(interior.sum())
    return dict(interior_px=interior_px, filled_px=filled_px,
                interior_uv_area=interior_px / float(res * res),
                filled_uv_area=filled_px / float(res * res),
                interior_ratio=(interior_px / filled_px if filled_px else 0.0),
                erosion_px=int(pad_px), bbox_px=int(W * H))


def atlas_texel_stats(V, VT, F, FT, groups, res=2048, unit_to_mm=1000.0, pads=(1, 2)):
    """全图集三层指标汇总：面积/方向密度、面边高、有效内部像素。"""
    rho_min = []; wmin = []; rho_area = []; w3 = []
    alt_px = []
    per = []
    for ci, faces in enumerate(groups):
        st = chart_texel_stats(V, VT, F, FT, faces, res=res, unit_to_mm=unit_to_mm)
        per.append(dict(chart=ci, **st))
        alt_px.append(st['min_altitude_px']['5'] if st['min_altitude_px']['5'] is not None else 0.0)
        # 重新收集加权值（chart_texel_stats 输出的分位不保留样本）
        for fi in faces:
            f = [int(x) for x in F[fi]]; ft = [int(x) for x in FT[fi]]
            p = [np.asarray(V[i], float) for i in f]
            uv = np.asarray(VT[[int(t) for t in ft]], float)
            a3 = 0.0; auv = 0.0
            for k in range(1, len(f)-1):
                a3 += 0.5*np.linalg.norm(np.cross(p[k]-p[0], p[k+1]-p[0]))
                auv += 0.5*abs((uv[k,0]-uv[0,0])*(uv[k+1,1]-uv[0,1])
                               - (uv[k+1,0]-uv[0,0])*(uv[k,1]-uv[0,1]))
            if a3 > 1e-16 and auv > 1e-16:
                rho_area.append((res/unit_to_mm)*np.sqrt(auv/a3)); w3.append(a3)
            for k in range(1, len(f)-1):
                a3t = 0.5*np.linalg.norm(np.cross(p[k]-p[0], p[k+1]-p[0]))
                res_j, _area = core.triangle_uv_jacobian(p[0], p[k], p[k+1], uv[0], uv[k], uv[k+1])
                if res_j is None:
                    continue
                J, _, _ = res_j
                sv = np.linalg.svd(J, compute_uv=False)
                rho_min.append((res/unit_to_mm)*float(sv[-1])); wmin.append(a3t)
    out = dict(res=res, unit_to_mm=unit_to_mm,
               rho_area_px_per_mm=_percentiles(rho_area, w3),
               rho_min_px_per_mm=_percentiles(rho_min, wmin),
               min_altitude_px_per_face_p95=float(np.percentile(alt_px, 5)) if alt_px else None,
               fraction_rho_min_below_0_5=float(np.mean(np.asarray(rho_min) < 0.5)) if rho_min else None,
               fraction_rho_min_below_1=float(np.mean(np.asarray(rho_min) < 1.0)) if rho_min else None,
               charts=per)
    for pad in pads:
        px = 0; filled = 0
        for faces in groups:
            st = effective_interior_pixels(VT, F, FT, faces, res=res, pad_px=pad)
            px += st['interior_px']; filled += st['filled_px']
        out['interior_px_pad%d' % pad] = px
        out['filled_px_pad%d' % pad] = filled
        out['interior_ratio_pad%d' % pad] = (px / filled if filled else 0.0)
        out['effective_uv_area_pad%d' % pad] = px / float(res * res)
    return out
