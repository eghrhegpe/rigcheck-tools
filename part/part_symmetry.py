# AI生成
"""part_symmetry.py — 左右不对称检测（不只是「看起来歪」）

    python3 _rigcheck/part/part_symmetry.py <x.obj> --bands 0-15,15-30,30-45,45-60,60-80

为什么（docs/917）：蕾娜的「右足只有平台底、左足有鞋面」是靠六视图肉眼发现的。
问题是这类不对称一旦漏看，就会把「一侧鞋口」当成整双鞋的边界写成语义。这里给一个可复算的
检查：按高度分带，分别统计**对称平面两侧**的表面面积，报每带的 delta。

口径（不许当语义判据）：
  * 对称平面自动取「水平两轴里中心偏移更小的那根」——站姿资产该轴即左右轴；
  * 面积＝三角度面积和，按**面重心**归侧，不按顶点（避免跨界三角重复计数）；
  * delta = |L − R| / max(L, R)，0 表示该带两侧等量；
  * 结论只说明「几何左右不等量」，**不说明哪边是鞋**、也不说明该不该签语义。

失败码：`NO_GEOMETRY_ON_SIDE`（一侧面积过小）、`EMPTY_BAND`（该带无面）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
from proc_io import write_json  # noqa: E402
import part_manifest as PM  # noqa: E402
import part_seg as PS  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, load_obj_faces, repo_rel  # noqa: E402

FLAG = 0.35      # delta 超过该值判「明显不等量」
WARN = 0.15
SHAPE_TOL = 3.5

# 12-15 用户裁决：这两条阈值只做候选筛查，不承担语义裁决。
# `SCREEN_PASS` 绝不等于 `SYMMETRIC_CONFIRMED`；`SCREEN_FLAG` 也不等于资产缺陷。
SYMMETRY_SCREENING_POLICY = {
    "area_delta_threshold": 0.35,
    "mirror_far_point_ratio_threshold": 0.35,
    "purpose": "candidate_screening",
    "authority": "non_semantic",
    "may_confirm_semantic": False,
    "may_reject_asset_asymmetry": False,
    "covers": ["band_area_delta", "mirror_shape_far_ratio", "one_sided_geometry"],
    "does_not_cover": ["multi_layer_same_place", "inner_outer_skin", "hidden_shell_count",
                       "material_or_semantic_assignment"],
    "known_blind_spot": "鞋壳与脚面共面时（蕾娜 15–60mm，p95 2.5mm）镜像判据看不见「被裸足顶替」",
}
SHAPE_FLAG = 0.35
SHAPE_WARN = 0.15
MIN_SPAN_RATIO = 1.05      # 全身跨度差不足 5% 视为左右/前后轴有歧义
MIN_AXIS_CONFIDENCE = 0.05


def _tri_areas(pts):
    """pts: (n,3,3) → 每三角面积（同单位²）。"""
    a = pts[:, 1] - pts[:, 0]
    b = pts[:, 2] - pts[:, 0]
    return 0.5 * np.linalg.norm(np.cross(a, b), axis=1)


def _face_centroid_area(V, faces):
    """→ (centroids (nf,3), areas (nf,), 每面三角数)。扇形三角化，不改变面序。"""
    cen = np.zeros((len(faces), 3), dtype=np.float64)
    area = np.zeros(len(faces), dtype=np.float64)
    for fi, f in enumerate(faces):
        idx = [i - 1 for i in f]
        if len(idx) < 3:
            continue
        p = V[idx]
        tri = np.stack([[p[0], p[k], p[k + 1]] for k in range(1, len(idx) - 1)])
        a = _tri_areas(tri)
        area[fi] = a.sum()
        # 面积加权重心
        wsum = a.sum()
        cen[fi] = (tri.mean(axis=1) * a[:, None]).sum(axis=0) / wsum if wsum > 0 else p.mean(axis=0)
    return cen, area


def side_mid(V, side_i):
    """左右分界的座标：取该轴 bbox 中点。

    不能用世界原点：丛雨网格整体落在 x>0（偏移约百毫米级），以原点作平面会把全部面判到一侧，
    得到「左侧 0 面积」的假象。
    """
    return 0.5 * (float(V[:, side_i].min()) + float(V[:, side_i].max()))


def _axis_ground_delta(V, faces, up_i, cand_i, band_top):
    """候选左右轴在「接地带」上的面积 delta——接地带通常最能代表左右对称性。"""
    cen, area = _face_centroid_area(V, faces)
    mid = side_mid(V, cand_i)
    m = cen[:, up_i] < band_top
    if not m.any():
        return 1.0, 0.0
    left = float(area[m & (cen[:, cand_i] < mid)].sum())
    right = float(area[m & (cen[:, cand_i] >= mid)].sum())
    big = max(left, right)
    return (abs(left - right) / big if big > 0 else 1.0), big


def infer_side_axis(V, faces=None, up_i=None, ground_mm=None):
    """推断上方向与左右轴，并把置信度、依据、歧义状态一起返回。

    左右轴 = 水平方向里全身跨度更大那条（站立类人形臂展 > 厚度）。五套实测 5/5，
    但这是推断，不是承诺：跨度差 <5% 时返回 `INDETERMINATE_AXIS`，不强行选轴。
    两种旧判据的反例见 docs/917 §四。
    """
    V = np.asarray(V, dtype=np.float64)
    if up_i is None:
        up_i, asym = PS.infer_up_axis(tuple(V[:, i] for i in range(3)))
    else:
        asym = None
    horiz = [i for i in range(3) if i != up_i]
    span = {}
    for i in horiz:
        lo, hi = np.percentile(V[:, i], [0.5, 99.5])
        span[i] = float(hi - lo)
    order = sorted(horiz, key=lambda i: -span[i])
    a, b = order[0], order[1]
    ratio = span[a] / max(span[b], 1e-9)
    info = {"up_axis": "xyz"[up_i], "span_mm": {("xyz"[k]): round(v, 1) for k, v in span.items()},
            "span_ratio": round(ratio, 3), "basis": "full_body_span", "asymmetry": asym}
    if faces is None or ratio >= MIN_SPAN_RATIO:
        info.update({"side_axis": "xyz"[a], "confidence": round(ratio - 1.0, 3), "status": "OK"})
    else:
        info.update({"side_axis": None, "confidence": round(ratio - 1.0, 3),
                     "status": "INDETERMINATE_AXIS"})
    return up_i, (a if info["side_axis"] else None), info


def bilateral_axis(axes, V=None, faces=None, ground_mm=None):
    """兼容旧调用：只要 (up_i, side_i, asym)。歧义时 side_i 返回 None。"""
    if V is None:
        up_i, asym = PS.infer_up_axis(axes)
        horiz = [i for i in range(3) if i != up_i]
        return up_i, min(horiz, key=lambda i: asym[i]), asym
    up_i, side_i, info = infer_side_axis(V, faces, ground_mm=ground_mm)
    return up_i, side_i, info.get("asymmetry")


def side_mid(V, side_i):
    """左右分界的座标：取该轴 bbox 中点。

    不能用世界原点：丛雨网格整体落在 x>0（偏移约百毫米级），以原点作平面会把全部面判到一侧，
    得到「左侧 0 面积」的假象。
    """
    return 0.5 * (float(V[:, side_i].min()) + float(V[:, side_i].max()))


def _axis_ground_delta(V, faces, up_i, cand_i, band_top):
    """候选左右轴在「接地带」上的面积 delta——接地带通常最能代表左右对称性。"""
    cen, area = _face_centroid_area(V, faces)
    mid = side_mid(V, cand_i)
    m = cen[:, up_i] < band_top
    if not m.any():
        return 1.0, 0.0
    left = float(area[m & (cen[:, cand_i] < mid)].sum())
    right = float(area[m & (cen[:, cand_i] >= mid)].sum())
    big = max(left, right)
    return (abs(left - right) / big if big > 0 else 1.0), big


def bilateral_axis(axes, V=None, faces=None, ground_mm=None):
    """左右轴：取水平方向里「全身跨度更大」的那条。

    依据：站立类人形的左右向跨度（臂展/肩宽）大于前后向厚度。五套实测
    （蕾娜 x839/z327、芳乃 x300/z745、百可花 x537/z739、丛雨 x362/z878、战舰 x304/z534）
    五条全中；两条旧判据都有反例：
    - 「中心偏移更小」：删掉一侧鞋面时中心被拉偏，会把左右轴判成前后轴；
    - 「接地带镜像一致性」：丛雨接地带含睡袍下摆，把 z 判成左右轴后又把左右判反（假阳性 0.49）；
    - 「足印 PCA」：芳乃最低 15mm 只有一只脚（两脚不等高），足印主轴不可信。
    跨度差 <5% 视为有歧义，退回接地带镜像一致性。
    已知失效模式：手臂下垂且披风/飘带特别长的角色，前后跨度可能反超左右。
    """
    up_i, asym = PS.infer_up_axis(axes)
    horiz = [i for i in range(3) if i != up_i]
    if V is None or faces is None:
        pick = min(horiz, key=lambda i: asym[i])
        return up_i, pick, asym
    span = {}
    for i in horiz:
        lo, hi = np.percentile(V[:, i], [0.5, 99.5])
        span[i] = float(hi - lo)
    order = sorted(horiz, key=lambda i: -span[i])
    a, b = order[0], order[1]
    if span[a] / max(span[b], 1e-9) - 1.0 > 0.05:
        return up_i, a, asym
    upv = V[:, up_i]
    top = float(ground_mm) if ground_mm is not None else float(np.min(upv) + 0.02 * (upv.max() - upv.min()) + 8.0)
    scored = []
    for i in horiz:
        d, big = _axis_ground_delta(V, faces, up_i, i, top)
        scored.append((d, -span[i], i))
    scored.sort()
    return up_i, scored[0][2], asym


def surface_samples(V, faces, spacing_mm=1.2, cap=400000):
    """三角面按面积均匀采样成点云（点-点最近邻在足够密时可近似点-面距离）。"""
    pts = []
    for f in faces:
        idx = [i - 1 for i in f]
        if len(idx) < 3:
            continue
        p = V[idx]
        for k in range(1, len(idx) - 1):
            tri = np.stack([p[0], p[k], p[k + 1]])
            a = _tri_areas(tri[None])[0]
            n = int(max(1, round(a / (spacing_mm ** 2))))
            n = min(n, 400)
            # 重心网格采样
            cnt = 0
            j = 1
            while cnt < n:
                row = []
                for i in range(j + 1):
                    u = i / j
                    for m in range(j - i + 1):
                        v = m / j
                        row.append(tri[0] * (1 - u - v) + tri[1] * u + tri[2] * v)
                pts.extend(row)
                cnt += len(row)
                j += 1
    P = np.asarray(pts, dtype=np.float64)
    if len(P) > cap:
        P = P[np.random.default_rng(7).choice(len(P), cap, replace=False)]
    return P


def mirror_support(cen, area, side_i, tol_mm=3.5, pts=None):
    """镜像支持度：把一侧的点镜像到另一侧，量到对侧最近点的距离。

    为什么面积 delta 不够（12-15 实测）：蕾娜少了一侧鞋面，但赤足自身的表面积与鞋面相当，
    面积 delta 只有 0.001–0.031（假阴性）。形状不同、面积相同的情况必须用**位置**判，
    不能用**量**判。
    """
    from scipy.spatial import cKDTree
    P = cen if pts is None else pts
    out = {}
    for side, sign in (("left", 1), ("right", -1)):
        m = (P[:, side_i] < 0) if side == "left" else (P[:, side_i] >= 0)
        other = ~m
        if m.sum() < 3 or other.sum() < 3:
            out[side] = None
            continue
        q = P[m].copy()
        q[:, side_i] *= -1.0
        tree = cKDTree(P[other])
        d, _ = tree.query(q, k=1)
        out[side] = {"points": int(m.sum()), "far_frac": float((d > tol_mm).mean()),
                     "p95_mm": float(np.percentile(d, 95)), "max_mm": float(d.max()),
                     "tol_mm": tol_mm}
    return out


def _band_shape(P, lo, hi, up_i, side_i, tol=SHAPE_TOL):
    """带内镜像形状支持度：把一侧采样点镜像过去，量到对侧最近采样点的距离。

    点-点距离在采样间距 << tol 时近似点-面距离；采样用 surface_samples，
    所以拓扑左右不一致（AI 生成常态）时不会因为顶点分布不同而虚高。
    """
    from scipy.spatial import cKDTree
    m = (P[:, up_i] >= lo) & (P[:, up_i] < hi)
    sub = P[m]
    L = sub[sub[:, side_i] < 0]
    R = sub[sub[:, side_i] >= 0]
    if len(L) < 16 or len(R) < 16:
        return {"status": "NO_GEOMETRY_ON_SIDE",
                "left_points": int(len(L)), "right_points": int(len(R))}
    Lm = L.copy(); Lm[:, side_i] *= -1.0
    dL, _ = cKDTree(R).query(Lm, k=1)
    Rm = R.copy(); Rm[:, side_i] *= -1.0
    dR, _ = cKDTree(L).query(Rm, k=1)
    d = np.concatenate([dL, dR])
    far = float((d > tol).mean())
    return {"far_frac": round(far, 3), "tol_mm": tol,
            "p50_mm": round(float(np.percentile(d, 50)), 2),
            "p95_mm": round(float(np.percentile(d, 95)), 2),
            "max_mm": round(float(d.max()), 2),
            "points": int(len(d))}


def _screen_verdict(rows):
    """三态：SCREEN_FLAG > SCREEN_INDETERMINATE > SCREEN_PASS。

    PASS 只表示「没触发筛查阈值」，不代表左右对称已确认，更不授权任何面集操作。
    """
    if any(r.get("status") == "FLAG" for r in rows):
        return "SCREEN_FLAG"
    if any(str(r.get("status", "")).startswith("INDETERMINATE") for r in rows):
        return "SCREEN_INDETERMINATE"
    if any(r.get("status") == "WARN" for r in rows):
        return "SCREEN_FLAG"
    return "SCREEN_PASS"


def scan(verts_mm, faces, bands, up_i=None, side_i=None, flag=FLAG):
    V = np.asarray(verts_mm, dtype=np.float64)
    _up, _side, axis_info = infer_side_axis(V, faces, up_i=up_i)
    if side_i is None:
        side_i = _side
    if up_i is None:
        up_i = _up
    asym = axis_info.get("asymmetry")
    if side_i is None:
        # 跨度歧义：不强行选轴，整份报 INDETERMINATE，把选择权交回人工
        rows = [{"band_mm": [lo, hi], "status": "INDETERMINATE_AXIS"} for lo, hi in bands]
        return {"up_axis": "xyz"[up_i], "side_axis": None, "side_mid_mm": None,
                "axis": axis_info, "asymmetry": None, "shape_tol_mm": SHAPE_TOL,
                "bands": rows, "verdict": _screen_verdict(rows),
                "policy": SYMMETRY_SCREENING_POLICY, "flagged_bands": []}
    cen, area = _face_centroid_area(V, faces)
    mid = side_mid(V, side_i)
    h = cen[:, up_i]
    s = cen[:, side_i] - mid
    P = surface_samples(V, faces)
    P = P.copy()
    P[:, side_i] -= mid
    rows = []
    for lo, hi in bands:
        m = (h >= lo) & (h < hi)
        if not m.any():
            rows.append({"band_mm": [lo, hi], "status": "EMPTY_BAND"})
            continue
        left = float(area[m & (s < 0)].sum())
        right = float(area[m & (s >= 0)].sum())
        if max(left, right) <= 1e-9:
            rows.append({"band_mm": [lo, hi], "status": "NO_GEOMETRY_ON_SIDE"})
            continue
        delta = abs(left - right) / max(left, right)
        shape = _band_shape(P, lo, hi, up_i, side_i)
        if shape.get("status") == "NO_GEOMETRY_ON_SIDE":
            # 一侧没面、另一侧有面，这本身就是不对称的最强形式；
            # 只有**两侧都**没几何（两侧 sample 都 <16）才算「无从比较」。
            both_empty = shape.get("left_points", 0) < 16 and shape.get("right_points", 0) < 16
            st = "INDETERMINATE_NO_GEOMETRY" if both_empty else "FLAG"
            row = {"band_mm": [lo, hi], "left_area_mm2": round(left, 1),
                   "right_area_mm2": round(right, 1), "delta": round(delta, 3),
                   **shape, "status": st}
            if not both_empty:
                row["note"] = "该带一侧无曲面，只有另一侧有几何"
            rows.append(row)
            continue
        far = shape["far_frac"]
        # 判据 = 面积占比差 与 形状远点占比 取严；两者都可能单独失效：
        # 面积法看不见「薄壳替换裸面」（蕾娜），形状法看不见「同样形状绕轴转」（rot90 若轴判错）
        status = "FLAG" if (delta > flag or far > SHAPE_FLAG) else (
            "WARN" if (delta > WARN or far > SHAPE_WARN) else "OK")
        row = {"band_mm": [lo, hi], "left_area_mm2": round(left, 1),
               "right_area_mm2": round(right, 1), "delta": round(delta, 3),
               **shape, "status": status}
        if status != "OK" and delta <= flag and far > SHAPE_FLAG:
            row["note"] = "面积相近但形状不等（镜像远点占比高）"
        rows.append(row)
    flagged = [r for r in rows if r.get("status") == "FLAG"]
    return {"up_axis": "xyz"[up_i], "side_axis": "xyz"[side_i],
            "side_mid_mm": round(mid, 1),
            "axis": axis_info,
            "asymmetry": (None if asym is None else {k: round(a, 3) for k, a in zip("xyz", asym)}),
            "shape_tol_mm": SHAPE_TOL,
            "bands": rows,
            "verdict": _screen_verdict(rows),
            "policy": SYMMETRY_SCREENING_POLICY,
            "flagged_bands": [r["band_mm"] for r in flagged]}


def measure(obj, bands, flag=FLAG):
    _nv, (xs, ys, zs), faces, _remap, _nq = load_obj_faces(obj)
    V = np.stack([xs, ys, zs], axis=1) * 1000.0
    V0 = np.stack([xs, ys, zs], axis=1) * 1000.0
    up_i, side_i, _asym = bilateral_axis((xs, ys, zs), V0, faces)
    rep = scan(V, faces, bands, up_i=up_i, side_i=side_i, flag=flag)
    rep["asset"] = repo_rel(obj)
    rep["sha256"] = PM.sha256_file(obj)
    rep["faces"] = len(faces)
    rep["params"] = {"bands": [list(b) for b in bands], "flag": flag, "warn": WARN,
                     "note": "面积按面重心归侧；delta 只表示几何不等量，不表示语义"}
    return rep


def report(rep) -> str:
    lines = [f"[SYM] {rep['asset']} · 上方向 {rep['up_axis']} · 左右轴 {rep['side_axis']} · 判读 {rep['verdict']}"]
    for r in rep["bands"]:
        if "delta" not in r:
            lines.append(f"  {r['band_mm'][0]:>5.0f}–{r['band_mm'][1]:<5.0f}mm  {r['status']}")
        else:
            extra = (f"  远点 {r['far_frac']:.3f} p95 {r['p95_mm']:>5.2f}mm"
                     if "far_frac" in r else "")
            lines.append(f"  {r['band_mm'][0]:>5.0f}–{r['band_mm'][1]:<5.0f}mm  "
                         f"左 {r['left_area_mm2']:>10.1f}  右 {r['right_area_mm2']:>10.1f}  "
                         f"Δ {r['delta']:.3f}{extra}  {r['status']}")
    if rep["flagged_bands"]:
        lines.append("  判为不对称的带：" + ", ".join(f"{a:.0f}–{b:.0f}mm" for a, b in rep["flagged_bands"]))
    return "\n".join(lines)


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0

    def opt(k, d=None):
        return argv[argv.index(k) + 1] if k in argv else d

    bands = []
    for part in (opt("--bands", "0-15,15-30,30-45,45-60,60-80,80-110") or "").split(","):
        if part.strip():
            a, b = part.split("-")
            bands.append((float(a), float(b)))
    rep = measure(argv[0], bands, float(opt("--flag", FLAG)))
    print(report(rep))
    if opt("--out"):
        Path(opt("--out")).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(opt("--out")), rep, indent=1, newline=True)
        print(f"[out] {opt('--out')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())