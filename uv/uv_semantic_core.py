# -*- coding: utf-8 -*-
"""uv_semantic_core.py — 语义 UV 实验的共享底层原语（纯 numpy，不依赖 bpy/scipy）。

抽入背景（2026-12-17）：v22/v23/v24 各轮各自拷贝 OBJ 读取、逐岛指标、翻转判定与
逐岛刚体旋转，已经出现同一岛两套读数的风险。本模块只收「稳定、可 golden 回归」的原语：
  - OBJ v/vt/vn/f 单次解析（委托 rigcheck_util.load_obj_vtn，唯一解析入口）、保行 vt 写回与
    源 vn/材质/分组/平滑组属性按面角对齐；
  - 逐面 UV Jacobian / 方向投影；
  - 单一面集合（chart / semantic region）的畸变、方向、纹素宽度指标（含未舍入 raw 版）；
  - UV 绕序翻面统计（对象级 VT 与局部 vertex→uv 两种取 UV 方式）；
  - 逐岛方向对齐角计算与刚体旋转。
策略（发根种子、λ 网格、质量门阈值、hair chart 集合）不在此模块内，留在实验目录。

口径：
  - V/VT/F/FT 均为 0-based；F/FT 为逐面角列表（与 OBJ f 行角序一致，多边形不预先三角化）。
  - chart 内畸变 = 面 3D/UV 面积比除以该集合比值中位数；dist = max(r, 1/r)；p50/p95/p99 按 3D
    面积加权。
  - 方向一致性：逐三角 J_f 把 3D 方向 D_f 映到 UV，逐面按 3D 面积加权得到平均方向，
    再取 y 分量（+1 = 完全指向 +UV V）；反转率 = 面积加权 y<0 比例。
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import numpy as np  # noqa: E402

from rigcheck_util import load_obj_vt, load_obj_vn, load_obj_vtn  # noqa: E402


def load_obj(path):
    """读 OBJ 为 (V, VT, F, FT)；V/VT 为 float ndarray，F/FT 为 object ndarray（面角序）。"""
    verts, vts, faces = load_obj_vt(path)
    V = np.array(verts, dtype=float) if verts else np.empty((0, 3), dtype=float)
    VT = np.array(vts, dtype=float) if vts else np.empty((0, 2), dtype=float)
    F = np.array([[int(vi) - 1 for vi in fv] for fv, _ft in faces], dtype=object) if faces else np.empty((0,), dtype=object)
    FT = np.array([[(int(ti) - 1 if ti is not None else -1) for ti in ft]
                   for _fv, ft in faces], dtype=object) if faces else np.empty((0,), dtype=object)
    return V, VT, F, FT


def _is_cyclic_rotation(a, b):
    """a/b 顶点序列是否仅循环旋转（允许 UV 修复旋转面角起点，拒绝绕向翻转）。"""
    if len(a) != len(b) or sorted(a) != sorted(b):
        return False
    if not a:
        return True
    doubled = list(a) + list(a)
    n = len(a)
    return any(doubled[k:k + n] == list(b) for k in range(n))


def _meta_has_content(meta):
    return bool(meta and (meta.get("mtllibs") or any(
        any(x is not None for x in st) for st in meta.get("face_states") or ())))


def align_obj_attributes(src_path, V_src, F_src, V_out, F_out, with_meta=True):
    """源 OBJ 属性按面角映射到输出；返回 (VN, FN, META)，无法安全对应则对应项为 None。

    严格前置条件：几何坐标逐点不变、面数不变、逐面顶点序列仅允许循环旋转（拒绝翻转绕向）。
    满足时：
      - 源 vn 完整（每面全有或全无；同一面同顶点重复且法线不同视为歧义）才返回 VN/FN；
      - 源含 mtllib/o/g/usemtl/s 时返回 META，按面序携带原始指令行；
      - 面序/拓扑不满足时三项全 None，宁可丢属性也不写错属性。
    """
    _verts, _vts, vns, faces0, meta = load_obj_vtn(src_path, with_meta=True)
    if len(faces0) != len(F_src) or len(F_out) != len(F_src):
        return None, None, None
    V_src = np.asarray(V_src, float); V_out = np.asarray(V_out, float)
    if V_src.shape != V_out.shape or not np.allclose(V_src, V_out, atol=1e-9):
        return None, None, None
    pairs = []
    for fi in range(len(F_out)):
        fsv = [int(v) for v in F_src[fi]]
        fov = [int(v) for v in F_out[fi]]
        if not _is_cyclic_rotation(fsv, fov):
            return None, None, None
        pairs.append((fsv, fov, faces0[fi][2]))

    normals_ok = bool(vns)
    fn_out = []
    any_valid = False
    for fsv, fov, src_row in pairs:
        present = [n is not None for n in src_row]
        if any(present) and not all(present):
            normals_ok = False
            break
        if not any(present):
            fn_out.append([-1] * len(fov))
            continue
        mp = {}
        for v, n in zip(fsv, src_row):
            n = int(n)
            if v in mp and mp[v] != n:
                normals_ok = False
                break
            mp[v] = n
        if not normals_ok:
            break
        row = [mp.get(v, -1) for v in fov]
        if any(n < 0 for n in row):
            normals_ok = False
            break
        any_valid = True
        fn_out.append(row)
    if not normals_ok or not any_valid:
        VN, FN = None, None
    else:
        VN, FN = np.asarray(vns, float), fn_out

    meta_out = meta if with_meta and _meta_has_content(meta) else None
    return VN, FN, meta_out


def align_obj_normals(src_path, V_src, F_src, V_out, F_out):
    """兼容入口：只返回 (VN, FN)，具体约束见 align_obj_attributes。"""
    VN, FN, _meta = align_obj_attributes(src_path, V_src, F_src, V_out, F_out, with_meta=False)
    return VN, FN


def write_obj_vt(src, dst, vt):
    """保留 src 的所有非 vt 行，只把 vt 行按 6 位小数重写为 vt。"""
    vt = np.asarray(vt, dtype=float)
    with open(src, encoding="utf-8", errors="ignore") as fh:
        lines = fh.readlines()
    vt_i = 0
    out = []
    for line in lines:
        if line.startswith("vt "):
            if vt_i >= len(vt):
                raise ValueError("vt lines exceed provided VT: %d" % len(vt))
            u, v = vt[vt_i]
            out.append("vt %.6f %.6f\n" % (u, v))
            vt_i += 1
        else:
            out.append(line)
    if vt_i != len(vt):
        raise ValueError("vt line count mismatch: file %d vs array %d" % (vt_i, len(vt)))
    with open(dst, "w", encoding="utf-8") as fh:
        fh.writelines(out)
    return dst


def triangle_uv_jacobian(p0, p1, p2, uv0, uv1, uv2):
    """返回 (J, bx, by) 与 3D 面积；J 的列是 dUV/d(局部 x), dUV/d(局部 y)。

    局部基：bx 沿 e1，by = n × bx；P2 的列是 e1/e2 在 (bx,by) 的坐标，
    UVe 的列是两条 3D 边对应的 UV 差，因此 J = UVe @ inv(P2)。
    """
    e1 = p1 - p0
    e2 = p2 - p0
    n = np.cross(e1, e2)
    area = 0.5 * np.linalg.norm(n)
    if area < 1e-14:
        return None, area
    n = n / (2 * area)
    l1 = np.linalg.norm(e1)
    if l1 < 1e-12:
        return None, area
    bx = e1 / l1
    by = np.cross(n, bx)
    P2 = np.array([[e1 @ bx, e2 @ bx], [e1 @ by, e2 @ by]])
    try:
        invP = np.linalg.inv(P2)
    except Exception:
        return None, area
    UVe = np.array([[uv1[0] - uv0[0], uv2[0] - uv0[0]],
                    [uv1[1] - uv0[1], uv2[1] - uv0[1]]])
    J = UVe @ invP
    return (J, bx, by), area


def face_uv_dir(p0, p1, p2, uv0, uv1, uv2, D3):
    res, area = triangle_uv_jacobian(p0, p1, p2, uv0, uv1, uv2)
    if res is None:
        return np.zeros(2), area, 0.0
    J, bx, by = res
    d = np.array([D3 @ bx, D3 @ by])
    dn = np.linalg.norm(d)
    if dn < 1e-9:
        return np.zeros(2), area, 0.0
    jd = J @ (d / dn)
    return jd, area, float(np.linalg.norm(jd))


def chart_metrics_raw(V, VT, F, FT, faces, D_map):
    """未舍入版单 chart 指标；chart_metrics() 负责与历史 JSON 相同的舍入。"""
    ratios = []
    wts = []
    jds = []
    jareas = []
    minwidth = 1e9
    uvarea = 0.0
    area3 = 0.0
    for fi in faces:
        f = F[fi]
        ft = FT[fi]
        uv = VT[[int(t) for t in ft]]
        p = [V[int(v)] for v in f]
        a3 = 0.0
        auv = 0.0
        for k in range(1, len(f) - 1):
            a3 += 0.5 * np.linalg.norm(np.cross(p[k] - p[0], p[k + 1] - p[0]))
            auv += 0.5 * abs((uv[k, 0] - uv[0, 0]) * (uv[k + 1, 1] - uv[0, 1])
                             - (uv[k, 1] - uv[0, 1]) * (uv[k + 1, 0] - uv[0, 0]))
        area3 += a3
        uvarea += auv
        if auv > 1e-14:
            if a3 > 0.0:
                ratios.append(a3 / auv)
                wts.append(a3)
            alts = []
            for k in range(len(f)):
                a = uv[k]
                b = uv[(k + 1) % len(f)]
                L = np.linalg.norm(b - a)
                if L > 1e-12:
                    alts.append(2 * auv / len(f) / L)
            if alts:
                minwidth = min(minwidth, min(alts))
        D = D_map.get(int(fi), np.array([0., -1., 0.])) if D_map is not None else np.array([0., -1., 0.])
        jd_acc = np.zeros(2)
        wsum = 0.0
        for k in range(1, len(f) - 1):
            jd, ar, _ = face_uv_dir(p[0], p[k], p[k + 1], uv[0], uv[k], uv[k + 1], D)
            jd_acc += ar * jd
            wsum += ar
        if wsum > 0:
            jd_acc /= wsum
            jds.append(jd_acc)
            jareas.append(a3)
    ratios = np.array(ratios)
    wts = np.array(wts)
    if len(ratios) == 0 or not (np.median(ratios) > 0.0):
        return dict(faces=len(faces), area3=0, uvarea=0, dist_p50=None, dist_p95=None,
                    dist_p99=None, dir_cons=0, reverse_frac=1, mean_angle_from_x=0.0,
                    min_width_px_1024=0, pixel_area_1024=0)
    ratio = ratios / np.median(ratios)
    dist = np.maximum(ratio, 1 / ratio)
    order = np.argsort(dist)
    cw = np.cumsum(wts[order]) / wts.sum()

    def q(qv):
        idx = order[np.searchsorted(cw, qv)]
        return float(dist[idx])

    cons = []
    rev = []
    vec = []
    for jd, ar in zip(jds, jareas):
        n = np.linalg.norm(jd)
        if n < 1e-9:
            continue
        cons.append(ar * jd[1] / n)
        rev.append(ar * (jd[1] < 0))
        vec.append(ar * jd / n)
    cons = float(np.sum(cons) / max(np.sum(jareas), 1e-12)) if jareas else 0.0
    revf = float(np.sum(rev) / max(np.sum(jareas), 1e-12)) if jareas else 1.0
    vsum = np.sum(vec, axis=0) if vec else np.zeros(2)
    angle = float(np.degrees(np.arctan2(vsum[1], vsum[0]))) if np.linalg.norm(vsum) > 1e-9 else 0.0
    return dict(faces=len(faces), area3=float(area3), uvarea=float(uvarea),
                dist_p50=q(0.5), dist_p95=q(0.95), dist_p99=q(0.99),
                dir_cons=cons, reverse_frac=revf, mean_angle_from_x=angle,
                min_width_px_1024=float(minwidth * 1024) if minwidth < 1e8 else 0.0,
                pixel_area_1024=float(uvarea * 1024 * 1024))


def chart_metrics(V, VT, F, FT, faces, D_map):
    """单 chart 指标（输出键与 v24 hair_common.chart_metrics 严格一致）。"""
    raw = chart_metrics_raw(V, VT, F, FT, faces, D_map)
    if raw["dist_p50"] is None:
        return dict(faces=len(faces), area3=0, uvarea=0, dist_p50=None, dist_p95=None, dist_p99=None,
                    dir_cons=0, reverse_frac=1, mean_angle_from_x=0.0,
                    min_width_px_1024=0, pixel_area_1024=0)
    return dict(faces=len(faces), area3=round(raw["area3"], 6), uvarea=round(raw["uvarea"], 6),
                dist_p50=round(raw["dist_p50"], 3), dist_p95=round(raw["dist_p95"], 3),
                dist_p99=round(raw["dist_p99"], 3), dir_cons=round(raw["dir_cons"], 4),
                reverse_frac=round(raw["reverse_frac"], 4),
                mean_angle_from_x=round(raw["mean_angle_from_x"], 2),
                min_width_px_1024=round(raw["min_width_px_1024"], 2),
                pixel_area_1024=round(raw["pixel_area_1024"], 1))


def flip_stats(V, F, faces, uv_getter, zero_tol=1e-12, inclusive_zero=False):
    """UV 绕序翻面统计（按面：任一面内扇形三角有向 UV 面积为负即记该面翻面）。

    zero_tol>0 时把 |signed area| <= zero_tol 视为退化不记翻面（与历史 baseline 的
    `cr < -1e-12` 一致）；inclusive_zero=True 时 `cr <= 0` 记翻面（与 dir_lscm 求解结果
    的历史口径一致）。返回 flips(面数) / flip_area_frac / total_area。
    """
    flips = 0
    flip_area = 0.0
    total_area = 0.0
    for fi in faces:
        f = F[fi]
        uv = np.asarray(uv_getter(fi), dtype=float)
        p = [V[int(v)] for v in f]
        a3 = 0.0
        bad = False
        for k in range(1, len(f) - 1):
            a3 += 0.5 * np.linalg.norm(np.cross(p[k] - p[0], p[k + 1] - p[0]))
            cr = ((uv[k, 0] - uv[0, 0]) * (uv[k + 1, 1] - uv[0, 1])
                  - (uv[k, 1] - uv[0, 1]) * (uv[k + 1, 0] - uv[0, 0]))
            if (cr <= 0.0) if inclusive_zero else (cr < -zero_tol):
                bad = True
        if bad:
            flips += 1
            flip_area += a3
        total_area += a3
    return dict(flips=flips, flip_area_frac=flip_area / max(total_area, 1e-12), total_area=total_area)


def flip_stats_obj(V, VT, F, FT, faces, zero_tol=1e-12, inclusive_zero=False):
    return flip_stats(V, F, faces, lambda fi: VT[[int(t) for t in FT[fi]]],
                      zero_tol=zero_tol, inclusive_zero=inclusive_zero)


def flip_stats_map(V, F, faces, uv_map, zero_tol=0.0, inclusive_zero=True):
    return flip_stats(V, F, faces, lambda fi: np.array([uv_map[int(v)] for v in F[fi]], dtype=float),
                      zero_tol=zero_tol, inclusive_zero=inclusive_zero)


def chart_align_angle(V, VT, F, FT, faces, D_map):
    """返回把逐面方向场的面积加权平均方向转到 +UV V 所需的逆时针旋转角（弧度）。"""
    acc = np.zeros(2)
    wsum = 0.0
    for fi in faces:
        f = F[fi]
        uv = VT[[int(t) for t in FT[fi]]]
        p = [V[int(v)] for v in f]
        Df = D_map[int(fi)]
        for k in range(1, len(f) - 1):
            jd, ar, _ = face_uv_dir(p[0], p[k], p[k + 1], uv[0], uv[k], uv[k + 1], Df)
            acc += ar * jd
            wsum += ar
    phi = np.arctan2(acc[1], acc[0]) if np.linalg.norm(acc) > 1e-12 else 0.0
    return np.pi / 2 - phi


def rotate_faces_uv(VT, F, FT, faces, alpha_rad, center=None):
    """原地旋转 faces 引用到的 vt 坐标（绕这些 vt 的均值中心）；返回被旋转的 vt 下标数组。"""
    seen = set()
    for fi in faces:
        for t in FT[fi]:
            ti = int(t)
            if ti < 0:
                raise ValueError("face %d has missing vt" % int(fi))
            seen.add(ti)
    ids = np.array(sorted(seen), dtype=int)
    if len(ids) == 0:
        return ids
    cen = VT[ids].mean(0) if center is None else np.asarray(center, dtype=float)
    ca, sa = np.cos(alpha_rad), np.sin(alpha_rad)
    R = np.array([[ca, -sa], [sa, ca]])
    VT[ids] = (VT[ids] - cen) @ R.T + cen
    return ids

def flip_breakdown(V, F, UVc, zero_tol=1e-12):
    """把 UV 翻转拆成「整岛镜像」与「岛内局部折叠」两类（与 uv_gate_tier L1 同口径）。

    V/F : 低模顶点与三角面（0-based）；UVc : (nf, 3, 2) 逐角点 UV。
    返回 dict(raw_flipped_faces, canonical_flipped_faces, local_fold_faces, mirror_faces,
             local_fold_face_ids, mirror_face_ids, local_fold_area_frac, mirror_area_frac)。
    整岛镜像：整 chart 的法线一致性扣绕序后仍全为负且无混合符号（可采样/可烘焙，
              仅纹理朝向镜像）；局部折叠：同 chart 混合符号或非整岛的反向面。
    """
    from uv import uv_injectivity as _inj

    V = np.asarray(V, float)
    F = np.asarray(F, dtype=object)
    UVc = np.asarray(UVc, float)
    nf = len(F)
    if nf == 0:
        return dict(raw_flipped_faces=0, canonical_flipped_faces=0,
                    local_fold_faces=0, mirror_faces=0,
                    local_fold_face_ids=[], mirror_face_ids=[],
                    local_fold_area_frac=0.0, mirror_area_frac=0.0)
    seen = {}
    VT, FT = [], []
    for fi in range(nf):
        row = []
        for k in range(3):
            key = (round(float(UVc[fi, k, 0]), 6), round(float(UVc[fi, k, 1]), 6))
            if key not in seen:
                seen[key] = len(VT)
                VT.append(UVc[fi, k])
            row.append(seen[key])
        FT.append(tuple(row))
    faces = list(range(nf))
    groups = _inj.chart_groups_from_corners(F, FT, faces)
    _par, _bad, _nonman, reversed_winding, _comps = _inj.face_orientation_parity(F, faces)

    raw_flip_ids, local_fold_ids, mirror_ids = set(), [], []
    total_area = 0.0
    local_area = 0.0
    mirror_area = 0.0
    for grp in groups:
        face_raw, face_can = {}, {}
        signed_can = 0.0
        for fi in grp:
            uv = UVc[fi]
            if not np.isfinite(uv).all():
                face_raw[fi] = 0.0
                face_can[fi] = 0.0
                continue
            a2 = float((uv[1, 0] - uv[0, 0]) * (uv[2, 1] - uv[0, 1]) -
                       (uv[1, 1] - uv[0, 1]) * (uv[2, 0] - uv[0, 0]))
            face_raw[fi] = a2
            mul = -1.0 if fi in reversed_winding else 1.0
            face_can[fi] = mul * a2
            abs_area = 0.5 * abs(a2)
            total_area += abs_area
            signed_can += 0.5 * face_can[fi]
        for fi, a2 in face_raw.items():
            if a2 < -zero_tol:
                raw_flip_ids.add(fi)
        flip = [fi for fi, a2 in face_can.items() if a2 < -zero_tol]
        is_mirror = (len(flip) == len(grp) and len(grp) > 0 and signed_can < 0)
        if is_mirror:
            mirror_ids.extend(flip)
            for fi in flip:
                uv = UVc[fi]
                a2 = float((uv[1, 0] - uv[0, 0]) * (uv[2, 1] - uv[0, 1]) -
                           (uv[1, 1] - uv[0, 1]) * (uv[2, 0] - uv[0, 0]))
                mirror_area += 0.5 * abs(a2)
        else:
            local_fold_ids.extend(flip)
            for fi in flip:
                uv = UVc[fi]
                a2 = float((uv[1, 0] - uv[0, 0]) * (uv[2, 1] - uv[0, 1]) -
                           (uv[1, 1] - uv[0, 1]) * (uv[2, 0] - uv[0, 0]))
                local_area += 0.5 * abs(a2)
    denom = max(total_area, 1e-18)
    return dict(raw_flipped_faces=len(raw_flip_ids),
                canonical_flipped_faces=len(set(local_fold_ids) | set(mirror_ids)),
                local_fold_faces=len(set(local_fold_ids)),
                mirror_faces=len(set(mirror_ids)),
                local_fold_face_ids=sorted(set(local_fold_ids)),
                mirror_face_ids=sorted(set(mirror_ids)),
                local_fold_area_frac=local_area / denom,
                mirror_area_frac=mirror_area / denom)
