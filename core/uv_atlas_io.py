# -*- coding: utf-8 -*-
"""UV 图集补位与 OBJ 写出：零 UV 面补位、零面积三角补入、OBJ 写出与几何数组一致性校验。

从 core.uv_legalize 拆出；公共入口由 core.uv_legalize 门面重导出。"""
import numpy as np
from core.uv_legalize_compat import facade as _facade

from core.mesh_io import (
    ObjAttributes, ObjFaceState, ObjMetadata, align_obj_attributes, load_obj_vtn,
)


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
    occ = _facade()._raster_occupancy(np.asarray(VT, float), F, FT, faces, R)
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
    _facade().write_uv_obj(path, V, VT, F, FT, attrs=attrs)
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
        return (F.tolist() == F2.tolist() and FT.tolist() == FT2.tolist())
    except (AttributeError, TypeError):
        for a, b in zip(F, F2):
            if [int(x) for x in a] != [int(x) for x in b]:
                return False
        for a, b in zip(FT, FT2):
            if [int(x) for x in a] != [int(x) for x in b]:
                return False
        return True
