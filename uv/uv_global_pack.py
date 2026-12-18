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

from uv import uv_injectivity as inj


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


def calibrate_chart_density(V, VT, F, FT, groups=None, target_uvarea=None):
    """按 chart 做均匀缩放，把所有 chart 的 3D 面积 / UV 面积 密度标定到同一目标值。

    用于把“各部件独立归一化/来源不同尺度”的 chart 喂给零缩放 `pack_charts_global` 之前，
    先消除跨 chart 纹素密度差；不改变 3D 几何，也不改变 chart 内相对形状与畸变。
    target_uvarea=None 时保持总 UV 面积不变；给定正数时把总 UV 面积统一缩放到该值
    （总 UV 面积 ≈ Σarea3 / target_density）。每个 chart 围绕自身 UV 质心缩放，输出重建为
    chart 独立 VT/FT；退化 chart（3D 或 UV 面积为 0）保持 scale=1 并记入 degenerate_charts。
    返回 dict(VT, FT, groups, scales, densities_before, densities_after, target_density,
              area3_total, uvarea_before, uvarea_after, degenerate_charts)。
    """
    VT = np.asarray(VT, float)
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    groups = [sorted(int(x) for x in gr) for gr in groups]
    all_assigned = sorted(fi for gr in groups for fi in gr)
    if all_assigned != list(range(len(F))):
        raise ValueError('groups must partition all faces exactly once')
    if target_uvarea is not None and float(target_uvarea) <= 0:
        raise ValueError('target_uvarea must be > 0')
    payloads = []
    area3s = []
    uvareas = []
    for ci, faces in enumerate(groups):
        if not faces:
            raise ValueError('empty chart %d' % ci)
        nodes, VTl, FTl = _chart_payload(VT, F, FT, faces)
        a3 = 0.0
        auv = 0.0
        for fi in faces:
            f = [int(v) for v in F[fi]]
            ft = [int(t) for t in FT[fi]]
            p = [np.asarray(V[v], float) for v in f]
            uv = VT[[int(t) for t in ft]]
            for k in range(1, len(f) - 1):
                a3 += 0.5 * float(np.linalg.norm(np.cross(p[k] - p[0], p[k + 1] - p[0])))
                auv += 0.5 * abs(float((uv[k, 0] - uv[0, 0]) * (uv[k + 1, 1] - uv[0, 1])
                                       - (uv[k, 1] - uv[0, 1]) * (uv[k + 1, 0] - uv[0, 0])))
        payloads.append((nodes, VTl, FTl))
        area3s.append(a3)
        uvareas.append(auv)
    tot_a3 = float(sum(area3s))
    tot_uv = float(sum(uvareas))
    if tot_a3 <= 1e-18:
        raise ValueError('total 3D area is zero')
    if target_uvarea is None:
        if tot_uv <= 1e-18:
            raise ValueError('total UV area is zero')
        tgt_uv = tot_uv
    else:
        tgt_uv = float(target_uvarea)
    T = tot_a3 / tgt_uv
    new_vt = []
    new_ft = [None] * len(F)
    scales = []
    dens_before = []
    dens_after = []
    degenerate = []
    for ci, (nodes, VTl, FTl) in enumerate(payloads):
        a3 = area3s[ci]
        auv = uvareas[ci]
        if a3 > 1e-18 and auv > 1e-18:
            r = a3 / auv
            s = math.sqrt(r / T)
            dens_before.append(float(r))
            dens_after.append(float(a3 / (auv * s * s)))
        else:
            s = 1.0
            degenerate.append(ci)
            dens_before.append(None)
            dens_after.append(None)
        scales.append(float(s))
        cent = VTl.mean(0)
        VTn = (VTl - cent) * s + cent
        base = len(new_vt)
        new_vt.extend(VTn.tolist())
        for li, fi in enumerate(groups[ci]):
            new_ft[fi] = [base + int(t) for t in FTl[li]]
    if any(row is None for row in new_ft):
        raise RuntimeError('internal error: some faces not written')
    uvarea_after = float(sum(uvareas[i] * scales[i] * scales[i] for i in range(len(groups))))
    return dict(VT=np.asarray(new_vt, float), FT=new_ft, groups=groups, scales=scales,
                densities_before=dens_before, densities_after=dens_after,
                target_density=float(T), area3_total=tot_a3,
                uvarea_before=tot_uv, uvarea_after=uvarea_after,
                degenerate_charts=degenerate)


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


def pack_charts_global(VT, F, FT, groups=None, resolution=1024, padding=1, margin=1,
                       targets=None, rotate_flags=None, allow_shrink=False,
                       shrink_trials=24, max_candidates=20000, verbose=False,
                       match_backend='auto'):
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
    """
    t0 = time.time()
    N = int(resolution); P = N - 1
    if N < 7:
        raise ValueError('resolution too small')
    if padding < 0 or margin < 0:
        raise ValueError('padding/margin must be >= 0')
    VT = np.asarray(VT, float)
    if groups is None:
        groups = inj.chart_groups_from_corners(F, FT, list(range(len(F))))
    groups = [sorted(int(x) for x in gr) for gr in groups]
    all_assigned = sorted(fi for gr in groups for fi in gr)
    if all_assigned != list(range(len(F))):
        raise ValueError('groups must partition all faces exactly once')
    nch = len(groups)
    if targets is not None and len(targets) != nch:
        raise ValueError('targets length must equal groups length')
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
    order = sorted(range(nch), key=lambda i: (-payload[i]['area'], payload[i]['cid']))

    from scipy.ndimage import binary_dilation
    occ = np.zeros((N, N), bool)
    placements_by_cid = {}
    struct = np.ones((2 * int(padding) + 1, 2 * int(padding) + 1), bool) if padding > 0 else None
    for idx in order:
        c = payload[idx]
        placed = None
        angs = [0] if not c['rotate_allowed'] else [0, 90, 180, 270]
        scales = [1.0] if not allow_shrink else [0.97 ** t for t in range(int(shrink_trials) + 1)]
        for scale in scales:
            for ang in angs:
                R = _rot_matrix(ang)
                pts_abs = c['VT'] @ R.T
                bmin0 = pts_abs.min(0)
                # 缩放围绕局部原点（减 bmin 后缩放），保持旋转后形状
                loc = (pts_abs - bmin0) * scale
                mask, W, H, bmin = _render_chart_mask(loc, c['FT'], P)
                if struct is not None:
                    # 先把 mask 放进四周各 padding 像素的 False 画布，再膨胀，得到真正向外扩 padding 的占据掩膜
                    pp = int(padding)
                    mp = np.zeros((H + 2 * pp, W + 2 * pp), bool)
                    mp[pp:pp + H, pp:pp + W] = mask
                    maskd = binary_dilation(mp, structure=struct)
                else:
                    maskd = mask
                Hd, Wd = maskd.shape
                if Hd > N - 2 * margin or Wd > N - 2 * margin:
                    continue
                if maskd.sum() > int((~occ).sum()):
                    continue
                valid = np.argwhere(_valid_offsets(~occ, maskd, backend=match_backend))
                if len(valid) == 0:
                    continue
                if margin > 0:
                    ok = ((valid[:, 0] >= margin) & (valid[:, 0] + Hd <= N - margin)
                          & (valid[:, 1] >= margin) & (valid[:, 1] + Wd <= N - margin))
                    valid = valid[ok]
                    if len(valid) == 0:
                        continue
                cand = valid
                if len(cand) > int(max_candidates):
                    sel = np.linspace(0, len(cand) - 1, int(max_candidates)).astype(int)
                    cand = cand[sel]
                # 质心目标：局部旋转/缩放后质心像素
                cent_abs = c['centroid'] @ R.T
                cent_local_px = (cent_abs - bmin0) * scale * P
                cx_px = cand[:, 1] + padding + cent_local_px[0]
                cy_px = cand[:, 0] + padding + cent_local_px[1]
                d2 = (cx_px - c['target'][0]) ** 2 + (cy_px - c['target'][1]) ** 2
                best = int(np.argmin(d2))
                oy, ox = int(cand[best, 0]), int(cand[best, 1])
                occ[oy:oy + Hd, ox:ox + Wd] |= maskd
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
                               % (c['cid'], payload[idx]['VT'][:, 0].ptp(), payload[idx]['VT'][:, 1].ptp(),
                                  len(scales), angs))
        placements_by_cid[c['cid']] = placed
        if verbose:
            print('  placed chart %d: scale=%.3f ang=%d centroid=(%.3f,%.3f)'
                  % (c['cid'], placed['scale'], placed['angle_deg'], placed['centroid'][0], placed['centroid'][1]),
                  flush=True)

    new_vt = []
    new_ft = [None] * len(F)
    for ci, c in enumerate(payload):
        pl = placements_by_cid[ci]
        base = len(new_vt)
        new_vt.extend(np.asarray(pl['new_uv'], float).tolist())
        for li, fi in enumerate(c['faces']):
            new_ft[fi] = [base + int(t) for t in c['FT'][li]]
    if any(row is None for row in new_ft):
        raise RuntimeError('internal error: some faces not written')
    placements = [placements_by_cid[i] for i in range(nch)]
    for pl in placements:
        pl.pop('new_uv', None)
    scales = [pl['scale'] for pl in placements]
    shrink_count = int(sum(1 for s in scales if s < 1.0 - 1e-12))
    stats = dict(resolution=N, padding=int(padding), margin=int(margin), charts=nch,
                 shrink_count=shrink_count, scale_all=(1.0 if shrink_count == 0 else float(min(scales))),
                 scale_min=float(min(scales)) if scales else 1.0,
                 scale_mean=float(np.mean(scales)) if scales else 1.0,
                 rotate_counts=dict((str(a), sum(1 for pl in placements if pl['angle_deg'] == a))
                                    for a in (0, 90, 180, 270)),
                 occupancy_dilated=float(occ.mean()), occupied_cells=int(occ.sum()),
                 new_vt=len(new_vt), elapsed_s=round(time.time() - t0, 2))
    return dict(VT=np.asarray(new_vt, float), FT=new_ft,
                groups=[sorted(g) for g in groups], placements=placements, stats=stats)