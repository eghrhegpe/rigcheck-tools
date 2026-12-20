# -*- coding: utf-8 -*-
"""uv_seam_metrics.py — 缝/UV 质量读数：片数、面积畸变、缝长、缝压折边比例；可选 xatlas 对照

    python3 _rigcheck/uv_seam_metrics.py part.obj [--xatlas] [--json out.json] [--png out.png]

为什么需要它（2026-12-10）：
  - 现成的 `uv_island_stats` 只回答「岛有几个、占多少地」，`uv_area_budget` 只回答
    「哪块贴图更清楚（texel density）」。两者都不回答「摊平后每片被拉伸多少」，
    而这正是 MeshTailor 那类「缝该切在哪」的方法要比的指标。
  - 本工具补三样：面积畸变分位、缝总长密度、缝压在折边上的比例。
    第三条是「贴图上会不会看到接缝」的直接代理：缝沿高曲率边切，肉眼最明显。

口径：
  - 片（chart）= UV 空间连通：共享边的两个面，若该边两端 UV 都相等则同片。
  - 面积畸变 = 面 3D 面积 / 面 UV 面积，除以本片面积比中位数做归一（片内统一缩放不算畸变），
    取 max(r, 1/r)，1.0 = 无畸变。
  - 契约缝 = 两侧面不同片（岛根不同）的网格边；缝长按 3D 长度累加，再用 sqrt(总表面积) 归一（量纲 1/长度）。
  - 真实 UV 跳变 = 内部流形边两侧、至少一端角点 UV 差 >1e-4 的边；同岛显式切口也计入。
    两口径并列输出，不能互相替代：岛根合并会少计同岛跳变，真实跳变也可能含同岛切口。
  - 折边 = 二面角 > --crease-deg（默认 40°）。缝压折边比例 = 折边上缝长 / 总缝长。
"""

from rigcheck_util import exit_cli  # noqa: E402
import argparse
import json
import math
import os
import sys

import numpy as np

from core import uv_peek as up          # 岛口径唯一实现（round(uv,4) 坐标键 + 可焊），不要另立一套
from proc_io import write_json  # noqa: E402
from core import uv_obj_io as _obj_io  # noqa: E402
from core import uv_geom as _geom  # noqa: E402
from core import uv_params as _uv_params  # noqa: E402
from core.uv_part_regions import classify_parts  # noqa: E402


# 单源 adapter：uv_obj_io.contract_tri_arrays（四元组契约不变）
load_obj = _obj_io.contract_tri_arrays


# 单源：uv_geom.face_areas3
face_areas3 = _geom.face_areas3


def face_areas2(UVp, F, UV):
    """UV 面积（带符号，取绝对值的两倍值）。"""
    a = UVp[UV[:, 1]] - UVp[UV[:, 0]]
    b = UVp[UV[:, 2]] - UVp[UV[:, 0]]
    return 0.5 * np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])


def build_edges(F):
    """返回 (E, face_of_edge) —— 每条无向边挂到相邻面列表。"""
    m = {}
    for fi, f in enumerate(F):
        for k in range(3):
            a, b = int(f[k]), int(f[(k + 1) % 3])
            key = (min(a, b), max(a, b))
            m.setdefault(key, []).append(fi)
    E = np.array(list(m.keys()), int)
    return E, [m[tuple(e)] for e in E]


def chart_id(F, UV, UVp, E, e2f):
    """并查集：共享边两端 UV 相等则同片。"""
    n = len(F)

    pairs = []

    # 面内角索引：顶点 -> 该面里的 loop 位置
    corner = []
    for fi, f in enumerate(F):
        corner.append({int(v): k for k, v in enumerate(f)})
    eps = 1e-9
    for ei, (a, b) in enumerate(E):
        fs = e2f[ei]
        if len(fs) != 2:
            continue
        f0, f1 = fs
        k0a, k0b = corner[f0][int(a)], corner[f0][int(b)]
        k1a, k1b = corner[f1][int(a)], corner[f1][int(b)]
        same = (np.allclose(UVp[UV[f0, k0a]], UVp[UV[f1, k1a]], atol=eps)
                and np.allclose(UVp[UV[f0, k0b]], UVp[UV[f1, k1b]], atol=eps))
        if same:
            pairs.append((f0, f1))
    # 面空间的连通：委托 core.topo.components（唯一实现源）。
    # 编号契约保住：旧实现按「fi 升序首见」给片号，这里对标签做同序重映射，
    # 输出逐位相同（E2 + E3），下游色相索引不受影响。
    from core.topo import components
    labels, _sizes = components(n, pairs)
    remap = {}
    out = np.zeros(n, int)
    for fi in range(n):
        lab = int(labels[fi])
        if lab not in remap:
            remap[lab] = len(remap)
        out[fi] = remap[lab]
    return out


def dihedral_deg(P, F, E, e2f):
    ang = np.full(len(E), 180.0)
    nrm = None
    for ei, (a, b) in enumerate(E):
        fs = e2f[ei]
        if len(fs) != 2:
            continue
        ns = []
        for f in fs:
            tri = F[f]
            pa, pb, pc = P[tri[0]], P[tri[1]], P[tri[2]]
            n = np.cross(pb - pa, pc - pa)
            ln = np.linalg.norm(n)
            ns.append(n / ln if ln > 1e-14 else np.zeros(3))
        c = float(np.clip(np.dot(ns[0], ns[1]), -1, 1))
        ang[ei] = math.degrees(math.acos(c))
    return ang


def visible_faces(P, F, res=512, front=True):
    """正交投影 z-buffer：从前（+Z）看，哪些面真的露在外面。

    法线朝向只是「大致朝观众」，披风挡在胸前、头发盖住后脑时它照样算「正面」。
    这里直接画一遍：每面光栅化进 res×res，深度取三角形内最大 z，谁在最前面谁可见。
    返回 (可见面布尔数组, 可见面积 mm²)。
    """
    xy = P[:, :2]
    dep = P[:, 2]
    lo = xy.min(0)
    span = max(float((xy.max(0) - lo).max()), 1e-9)
    px = (xy - lo) / span * (res - 1)
    zbuf = np.full((res, res), -np.inf)
    fid = np.full((res, res), -1, int)
    for fi in range(len(F)):
        a, b, c = F[fi]
        xs = px[[a, b, c], 0]
        ys = px[[a, b, c], 1]
        x0, x1 = int(max(np.floor(xs.min()), 0)), int(min(np.ceil(xs.max()), res - 1))
        y0, y1 = int(max(np.floor(ys.min()), 0)), int(min(np.ceil(ys.max()), res - 1))
        if x1 < x0 or y1 < y0:
            continue
        gx, gy = np.meshgrid(np.arange(x0, x1 + 1) + 0.5, np.arange(y0, y1 + 1) + 0.5)
        d = (ys[1] - ys[2]) * (xs[0] - xs[2]) + (xs[2] - xs[1]) * (ys[0] - ys[2])
        if abs(d) < 1e-12:
            continue
        l0 = ((ys[1] - ys[2]) * (gx - xs[2]) + (xs[2] - xs[1]) * (gy - ys[2])) / d
        l1 = ((ys[2] - ys[0]) * (gx - xs[2]) + (xs[0] - xs[2]) * (gy - ys[2])) / d
        l2 = 1.0 - l0 - l1
        ins = (l0 >= -1e-9) & (l1 >= -1e-9) & (l2 >= -1e-9)
        if not ins.any():
            continue
        z = l0 * dep[a] + l1 * dep[b] + l2 * dep[c]
        sub_z = zbuf[y0:y1 + 1, x0:x1 + 1]
        sub_f = fid[y0:y1 + 1, x0:x1 + 1]
        upd = ins & (z > sub_z)
        sub_z[upd] = z[upd]
        sub_f[upd] = fi
    vis = np.zeros(len(F), bool)
    vis[np.unique(fid[fid >= 0])] = True
    return vis, float(face_areas3(P, F)[vis].sum())


def face_normals(P, F):
    """面积加权的面法线（未归一化就是 2×面积×单位法线）"""
    n = np.cross(P[F[:, 1]] - P[F[:, 0]], P[F[:, 2]] - P[F[:, 0]])
    ln = np.linalg.norm(n, axis=1)
    return n / np.maximum(ln, 1e-14)[:, None]


def weld_by_position(P, F, UV, eps=1e-5):
    """按位置焊顶点，把「xatlas 按片复制出来的重复顶点」并回去。

    不焊的话，xatlas 的输出里缝两侧根本没有共享边（顶点 id 不同），
    缝长会读成 0、片数照旧——这是上一版的假读数。
    """
    key = np.round(P / (eps * max(1.0, float(np.abs(P).max())))).astype(np.int64)
    _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
    return inv.astype(int), first


_MEASURE_DEFAULTS = {
    "crease_deg": 40.0, "label": "", "front_deg": 60.0, "return_masks": False,
}
normalize_measure_params = _uv_params.make_param_normalizer(
    _MEASURE_DEFAULTS, "seam_measure")


def _measure_weld_inputs(P, F, UV):
    inv, first = weld_by_position(P, F, UV)
    Fw = inv[F]
    if len(np.unique(Fw)) < len(P):
        P = P[first]
        F = Fw
    return P, F


def _measure_chart_roots(P, F, UVp, UV):
    corners, nchart = up.uv_island_labels((F + 1).tolist(), (UV + 1).tolist(),
                                          UVp.tolist(), len(P))
    root = np.full(len(F), -1, int)
    for fi, c in enumerate(corners):
        if c:
            root[fi] = int(c[0])
    return root, nchart


def _measure_distortion(A3, A2, root, good):
    r = np.ones(len(A3))
    for cid in np.unique(root[root >= 0]):
        m = (root == cid) & good
        if not m.any():
            continue
        base = np.median(A3[m] / A2[m])
        if base > 0:
            r[m] = (A3[m] / A2[m]) / base
    r = np.clip(r, 1e-6, None)
    return np.maximum(r, 1.0 / r)


def _measure_topology_fields(ctx):
    P = ctx["P"]; F = ctx["F"]; UVp = ctx["UVp"]; UV = ctx["UV"]
    root = ctx["root"]; E = ctx["E"]; e2f = ctx["e2f"]
    # 缝 = 两侧面岛根不同的内部边
    seam = np.zeros(len(E), bool)
    for ei, fs in enumerate(e2f):
        if len(fs) != 2:
            continue
        ra, rb = root[fs[0]], root[fs[1]]
        if ra >= 0 and rb >= 0 and ra != rb:
            seam[ei] = True
    L = np.linalg.norm(P[E[:, 0]] - P[E[:, 1]], axis=1)
    ang = dihedral_deg(P, F, E, e2f)
    on_crease = seam & (ang > ctx["crease_deg"])
    # 第二口径：真实 UV 跳变边（内部流形边上，至少一端角点 UV 差 > ATOL）。
    uv_gap = np.zeros(len(E), bool)
    uv_gap_atol = 1e-4
    for ei, fs in enumerate(e2f):
        if len(fs) != 2:
            continue
        f0, f1 = fs
        diff = 0.0
        for v in (int(E[ei, 0]), int(E[ei, 1])):
            k0 = int(np.where(F[f0] == v)[0][0])
            k1 = int(np.where(F[f1] == v)[0][0])
            d = np.abs(UVp[UV[f0, k0]] - UVp[UV[f1, k1]])
            diff = max(diff, float(d.max()))
        if diff > uv_gap_atol:
            uv_gap[ei] = True
    ctx.update(L=L, ang=ang, seam=seam, on_crease=on_crease, uv_gap=uv_gap,
               seam_len=float(L[seam].sum()), uv_gap_len=float(L[uv_gap].sum()),
               uv_gap_on_crease=uv_gap & (ang > ctx["crease_deg"]))


def _measure_visibility_fields(ctx):
    P = ctx["P"]; F = ctx["F"]; E = ctx["E"]; e2f = ctx["e2f"]
    seam = ctx["seam"]; uv_gap = ctx["uv_gap"]; L = ctx["L"]; A3 = ctx["A3"]
    area = float(A3.sum())
    # 正面缝：OBJ 空间里正对观众的方向是 +Z（Blender -Y 经 (x,z,-y) 映射到 +Z）。
    nrm = face_normals(P, F)
    front_face = nrm[:, 2] > math.cos(math.radians(ctx["front_deg"]))
    front_len = 0.0
    for ei in np.flatnonzero(seam):
        fs = e2f[ei]
        nm = nrm[fs[0]] + nrm[fs[1]]
        ln = float(np.linalg.norm(nm))
        nm = nm / ln if ln > 1e-12 else nm
        if nm[2] > math.cos(math.radians(ctx["front_deg"])):
            front_len += float(L[ei])
    front_area = float(A3[front_face].sum())
    # 看得见的缝：把「法线朝观众」换成「正交投影后真的露在最前面」（挡住的也算不露）
    try:
        vis, vis_area = visible_faces(P, F)
    except Exception:                                     # pragma: no cover
        vis, vis_area = front_face, front_area
    vis_seam_len = 0.0
    for ei in np.flatnonzero(seam):
        fs = e2f[ei]
        if vis[fs[0]] and vis[fs[1]]:
            vis_seam_len += float(L[ei])
    uv_gap_vis_len = 0.0
    for ei in np.flatnonzero(uv_gap):
        fs = e2f[ei]
        if vis[fs[0]] and vis[fs[1]]:
            uv_gap_vis_len += float(L[ei])
    ctx.update(area=area, front_len=front_len, front_area=front_area, vis=vis,
               vis_area=vis_area, vis_seam_len=vis_seam_len, uv_gap_vis_len=uv_gap_vis_len)


def _measure_summary(ctx, label, nchart):
    L = ctx["L"]; ang = ctx["ang"]; seam = ctx["seam"]; seam_len = ctx["seam_len"]
    uv_gap = ctx["uv_gap"]; uv_gap_len = ctx["uv_gap_len"]
    uv_gap_on_crease = ctx["uv_gap_on_crease"]; on_crease = ctx["on_crease"]
    area = ctx["area"]; dist = ctx["dist"]; good = ctx["good"]
    dgood = dist[good]
    if dgood.size:
        d50, d95, d99, dmax = (float(np.percentile(dgood, 50)),
                               float(np.percentile(dgood, 95)),
                               float(np.percentile(dgood, 99)),
                               float(dgood.max()))
    else:
        # 全部面退化（3D 面积或 UV 面积为 0）：没有可算畸变的样本，给 0 哨兵而不是让 np.percentile 崩。
        d50 = d95 = d99 = dmax = 0.0
    front_len = ctx["front_len"]; front_area = ctx["front_area"]
    vis_area = ctx["vis_area"]; vis_seam_len = ctx["vis_seam_len"]
    return {
        "label": label,
        "faces": int(len(ctx["F"])),
        "charts": int(nchart),
        "area_mm2": round(area, 1),
        "seam_len_mm": round(seam_len, 1),
        "seam_per_sqrt_area": round(seam_len / math.sqrt(area + 1e-12), 4),
        "seam_edges": int(seam.sum()),
        "uv_gap_len_mm": round(uv_gap_len, 1),
        "uv_gap_per_sqrt_area": round(uv_gap_len / math.sqrt(area + 1e-12), 4),
        "uv_gap_edges": int(uv_gap.sum()),
        "uv_gap_on_crease_mm": round(float(L[uv_gap_on_crease].sum()), 1),
        "uv_gap_on_crease_frac": round(float(L[uv_gap_on_crease].sum() / (uv_gap_len + 1e-12)), 3),
        "uv_gap_vis_mm": round(ctx["uv_gap_vis_len"], 1),
        "dist_p50": round(d50, 3),
        "dist_p95": round(d95, 3),
        "dist_p99": round(d99, 3),
        "dist_max": round(dmax, 3),
        "seam_on_crease_frac": round(float(L[on_crease].sum() / (seam_len + 1e-12)), 3),
        "seam_on_crease_mm": round(float(L[on_crease].sum()), 1),
        "crease_edges": int((ang > ctx["crease_deg"]).sum()),
        "front_area_frac": round(front_area / (area + 1e-12), 3),
        "seam_front_mm": round(front_len, 1),
        "seam_front_frac": round(front_len / (seam_len + 1e-12), 3),
        "seam_front_enrich": round((front_len / (seam_len + 1e-12))
                                   / (front_area / (area + 1e-12) + 1e-12), 2),
        "vis_area_frac": round(vis_area / (area + 1e-12), 3),
        "seam_vis_mm": round(vis_seam_len, 1),
        "seam_vis_frac": round(vis_seam_len / (seam_len + 1e-12), 3),
        "seam_vis_enrich": round((vis_seam_len / (seam_len + 1e-12))
                                 / (vis_area / (area + 1e-12) + 1e-12), 2),
    }


def measure(P, F, UVp, UV, params=None, **overrides):
    cfg = normalize_measure_params(params, **overrides)
    # 位置焊接：原件本来就共享顶点，xatlas 输出靠它把重复顶点并回去（否则缝长读 0）
    P, F = _measure_weld_inputs(P, F, UV)
    A3 = face_areas3(P, F)
    A2 = face_areas2(UVp, F, UV)
    good = (A3 > 1e-14) & (A2 > 1e-14)
    E, e2f = build_edges(F)
    root, nchart = _measure_chart_roots(P, F, UVp, UV)
    dist = _measure_distortion(A3, A2, root, good)
    ctx = dict(P=P, F=F, UVp=UVp, UV=UV, E=E, e2f=e2f, root=root, A3=A3,
               dist=dist, good=good, crease_deg=cfg["crease_deg"],
               front_deg=cfg["front_deg"])
    _measure_topology_fields(ctx)
    _measure_visibility_fields(ctx)
    res = _measure_summary(ctx, cfg["label"], nchart)
    if cfg["return_masks"]:
        return res, root, dist, {"P": P, "F": F, "E": E, "seam": ctx["seam"],
                                 "vis": ctx["vis"], "uv_gap": ctx["uv_gap"], "angles": ctx["ang"]}
    return res, root, dist


def xatlas_uv(V, F):
    """xatlas 重新摊平。先丢掉退化面（重复索引 / 零面积）：Tripo 件里这类面很多，
    不丢会让 xatlas 的 python 包装在逐面数组上广播失败。"""
    import xatlas
    n0 = len(F)
    keep = (F[:, 0] != F[:, 1]) & (F[:, 1] != F[:, 2]) & (F[:, 0] != F[:, 2])
    Fk = F[keep]
    A = face_areas3(V, Fk)
    keep2 = A > 1e-12
    Fk = Fk[keep2]
    used = np.unique(Fk)
    remap = -np.ones(len(V), int)
    remap[used] = np.arange(len(used))
    Vk = V[used]
    Fk = remap[Fk]
    vmapping, indices, uvs = xatlas.parametrize(Vk.astype(np.float32), Fk.astype(np.uint32))
    P2 = Vk[vmapping]
    F2 = np.asarray(indices).reshape(-1, 3).astype(int)
    # xatlas 按片复制了顶点：一个输出顶点只有一个 UV，所以每角 UV 索引就等于顶点索引
    UV2 = F2.copy()
    return P2, F2, uvs.astype(float), UV2, n0 - len(Fk)


def layout_png(P, F, UVp, UV, cid, dist, out, title=""):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.collections import PolyCollection
        from matplotlib import cm, colors as mcolors
    except Exception as e:                                # pragma: no cover
        print("PNG SKIP 无 matplotlib: %s" % e)
        return None
    polys = UVp[UV]                                      # (nF, 3, 2)
    norm = mcolors.LogNorm(vmin=1.0, vmax=max(2.0, float(np.percentile(dist, 99))))
    cmap = plt.get_cmap("coolwarm")
    fig, ax = plt.subplots(figsize=(7, 7), dpi=150)
    pc = PolyCollection(polys, array=dist, cmap=cmap, norm=norm, edgecolors="none")
    ax.add_collection(pc)
    ax.autoscale_view()
    ax.set_aspect("equal")
    ax.set_title("%s｜%d faces, %d charts, dist p95 %.2f" % (
        title, len(F), int(len(np.unique(cid[cid >= 0]))), float(np.percentile(dist, 95))), fontsize=9)
    ax.set_xticks([])
    ax.set_yticks([])
    cb = fig.colorbar(pc, ax=ax, fraction=0.046, pad=0.02)
    cb.set_label("area distortion (chart-normalized)", fontsize=8)
    fig.tight_layout()
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    return out


def matched_faces(v, f, p, g, tolerance=2e-6):
    """Y-up, same origin. Require a bijection of distinct positions before comparing faces."""
    from scipy.spatial import cKDTree
    from collections import Counter
    height = np.ptp(v[:, 1])
    if height <= 0 or np.ptp(p[:, 1]) <= 0:
        raise ValueError("zero height")
    scale = height / np.ptp(p[:, 1])
    a, ia = np.unique(v, axis=0, return_inverse=True)
    b, ib = np.unique(p, axis=0, return_inverse=True)
    dist, ix = cKDTree(a).query(b * scale)
    if len(a) != len(b) or len(np.unique(ix)) != len(a) or dist.max() > tolerance * height:
        raise ValueError("position mismatch: cannot compare UV cuts")
    left = list(map(tuple, np.sort(ia.ravel()[f])))
    right = list(map(tuple, np.sort(ix[ib.ravel()[g]])))
    ca, cb = Counter(left), Counter(right)
    lookup = {key: i for i, key in enumerate(right) if cb[key] == 1 and ca[key] == 1}
    match = np.array([lookup.get(key, -1) for key in left])
    n = int((match >= 0).sum())
    if not n:
        raise ValueError("no unambiguous common triangles")
    return match, dict(positions=len(a), reference_scale=float(scale), max_error_height=float(dist.max()/height),
                       matched=n, excluded_local=len(f)-n, excluded_reference=len(g)-n)


def compare_regions(source, reference, crease, png=""):
    """Use identical edge lengths, camera and anatomical labels on both sides."""
    v, f, ft, u = load_obj(source)
    p, g, gt, b = load_obj(reference)
    match, proof = matched_faces(v, f, p, g)
    if ft.min() < 0 or gt.min() < 0:
        raise ValueError("complete UVs required")
    unit = 1000. if np.abs(v).max() < 10 else 1.
    def audit(x, faces, tex, indices):
        return measure(x[:, [2, 1, 0]] * [-unit, unit, unit], faces, tex, indices,
                       crease_deg=crease, return_masks=True)
    local, _, _, lm = audit(v, f, u, ft)
    ref, _, _, rm = audit(p, g, b, gt)
    parts = classify_parts(v, f, build_edges(f)[1])
    def pairs(mask):
        _, adj = build_edges(mask['F'])
        return {tuple(sorted(fs)): i for i, fs in enumerate(adj) if len(fs) == 2}
    left, right = pairs(lm), pairs(rm)
    angles = lm['angles']
    normals = face_normals(lm['P'], lm['F'])
    rows = {}
    kept = 0
    lines = []
    for (i, j), k in left.items():
        h = right.get(tuple(sorted((match[i], match[j]))))
        if h is None:
            continue
        kept += 1
        x, y = lm['P'][lm['E'][k]]
        length = float(np.linalg.norm(x-y))
        region = str(parts[i]) if parts[i] == parts[j] else 'interface'
        l, r = lm['uv_gap'][k], rm['uv_gap'][h]
        visible = lm['vis'][i] and lm['vis'][j]
        if visible and (l or r):
            lines.append((x, y, l, r))
        for key in (region, 'total'):
            row = rows.setdefault(key, dict.fromkeys(('local','reference','both','local_visible',
                'reference_visible','local_crease','reference_crease','local_internal','reference_internal',
                'local_back','reference_back','local_vertical','reference_vertical'), 0.))
            if l and r:
                row['both'] += length
            for tag, gap, internal in [('local', l, not lm['seam'][k]), ('reference', r, not rm['seam'][h])]:
                if gap:
                    row[tag] += length
                    if normals[i, 2] + normals[j, 2] < 0:
                        row[tag+'_back'] += length
                    if abs(x[1]-y[1]) >= length * math.cos(math.radians(30)):
                        row[tag+'_vertical'] += length
                    if visible:
                        row[tag+'_visible'] += length
                    if angles[k] > crease:
                        row[tag+'_crease'] += length
                    if internal:
                        row[tag+'_internal'] += length
    if png:
        from PIL import Image, ImageDraw, ImageFont
        im = Image.new('RGB', (3200, 2300), '#101927')
        draw = ImageDraw.Draw(im)
        points = lm['P'][:, :2]
        center = (points.min(0)+points.max(0))/2
        factor = np.array([2000,-2000])/np.ptp(points[:,1])
        def project(x, side):
            return tuple((x[:2]-center)*factor+[800+1600*side,1190])
        for side, title in enumerate(('LOCAL', 'REFERENCE')):
            color = ('#ff9770', '#4ce5ce')[side]
            draw.text((800+1600*side,90), title, font=ImageFont.load_default(size=56), fill=color, anchor='mm')
            for tri in lm['F']:
                draw.polygon([project(points[i],side) for i in tri], fill='#29394d')
            for x,y,l,r in lines:
                if (l,r)[side]:
                    draw.line([project(x,side),project(y,side)], fill='#ffffff' if l and r else color, width=5)
        im.resize((1600,1150),Image.Resampling.LANCZOS).save(png)
    proof.update(common_edges=kept, local_edges=len(left), reference_edges=len(right))
    return dict(source=str(source), reference=str(reference), correspondence=proof, local=local,
                reference_metrics=ref, crease_deg=crease,
                common_mm={k:{t:round(x, 3) for t,x in row.items()} for k,row in rows.items()})


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("obj")
    ap.add_argument("--xatlas", action="store_true", help="额外跑一遍 xatlas 重新摊平作对照")
    ap.add_argument("--crease-deg", type=float, default=40.0)
    ap.add_argument("--json", default="")
    ap.add_argument("--png", default="")
    ap.add_argument("--compare-regions", help="reference OBJ for Y-up +X-front T-pose seam comparison")
    a = ap.parse_args(argv)
    if a.compare_regions:
        if a.xatlas or not a.json:
            ap.error("--compare-regions requires --json and excludes --xatlas")
        result = compare_regions(a.obj, a.compare_regions, a.crease_deg, a.png)
        write_json(a.json, result, indent=2)
        print("UVSEAM", result["correspondence"], result["common_mm"]["total"])
        return 0

    V, F, UV, UVp = load_obj(a.obj)
    scale = 1000.0 if np.abs(V).max() < 10 else 1.0      # 米制资产换到 mm
    V = V * scale
    name = os.path.splitext(os.path.basename(a.obj))[0]
    res0, cid0, d0 = measure(V, F, UVp, UV, crease_deg=a.crease_deg, label=name + "｜原件")
    rows = [res0]
    if a.png:
        layout_png(V, F, UVp, UV, cid0, d0, a.png, title=res0["label"])
    if a.xatlas:
        try:
            P2, F2, UVp2, UV2, dropped = xatlas_uv(V, F)
            res1, cid1, d1 = measure(P2, F2, UVp2, UV2, crease_deg=a.crease_deg, label=name + "｜xatlas")
            res1["dropped_degenerate_faces"] = int(dropped)
            rows.append(res1)
            if a.png:
                layout_png(P2, F2, UVp2, UV2, cid1, d1, a.png.replace(".png", "_xatlas.png"),
                           title=res1["label"])
        except Exception as e:
            rows.append({"label": name + "｜xatlas", "error": str(e)})

    for r in rows:
        if "error" in r:
            print("UVSEAM %s｜xatlas 失败 %s" % (name, r["error"]))
            continue
        print("UVSEAM %s｜片 %d｜契约缝 %.0fmm(密度 %.2f/√mm)｜可见 %.0fmm(%.0f%%，浓缩 %.2f)"
              "｜真实UV跳变 %.0fmm(边 %d)｜畸变 p50 %.2f p95 %.2f p99 %.2f max %.2f｜缝压折边 %.1f%%"
              % (r["label"], r["charts"], r["seam_len_mm"], r["seam_per_sqrt_area"],
                 r["seam_vis_mm"], r["seam_vis_frac"] * 100, r["seam_vis_enrich"],
                 r["uv_gap_len_mm"], r["uv_gap_edges"],
                 r["dist_p50"], r["dist_p95"], r["dist_p99"], r["dist_max"],
                 r["seam_on_crease_frac"] * 100))
    if a.json:
        write_json(a.json, rows, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(exit_cli(main))
