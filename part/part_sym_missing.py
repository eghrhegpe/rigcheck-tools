# AI生成
"""part_sym_missing.py — 生成对侧「未选镜像对应」候选面集 RIGHT_SIDE_UNSELECTED_MIRROR_CANDIDATES

命名（12-15 用户裁定）：不叫「缺失面」。右侧几何是存在的，缺的是选区覆盖。

用途（docs/917 §五，用户 12-15 裁决）：
    左右图像对称不能成为补面授权。本工具只产出一份**可审查的原始面号集合**，
    每个面附带匹配距离与支撑点数，交给人工在六视图里逐面判定。

三个面集严格分开：
    v2_selected               当前 Override 已选面（不许改）
    unselected_mirror_candidate 本工具产出：镜像对应但 v2 未选中的面（对外标签
                               RIGHT_SIDE_UNSELECTED_MIRROR_CANDIDATES；candidate_source
                               枚举仍用已冻结的 symmetry_missing_candidate）
    manually_verified_shoe    人工判定后另建，不在本工具职责内

口径：
  * 左右平面 = 该轴 bbox 中线（side_mid），左右轴由 infer_side_axis 给，歧义时直接拒跑
  * 匹配 = 左侧已选面采样点镜像后，落到右侧某面的最近距离；3.5mm 只是**候选对应**阈值，
    绝不作为面集自动认领阈值，因此报告里必须同时给距离分布、未匹配面积、多对一统计
  * 输出 JSON 只写候选面号与统计，不写 review_status、不写 confirmed
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json
import sys
from pathlib import Path

import numpy as np

if __package__:
    from . import part_symmetry as S
    from .part_measure import repo_rel
    from .part_manifest import sha256_of
else:
    import part_symmetry as S
    from part_measure import repo_rel
    from part_manifest import sha256_of
from rigcheck_util import load_obj_faces

TOL_MM = 3.5
BAND_DEFAULT = (15.0, 60.0)


def surface_samples_with_face(V, faces, face_ids, spacing_mm=1.2, cap=200000):
    """只采样指定面（1-based 面号），返回 (点, 面号)。

    与 part_symmetry.surface_samples 同一套重心采样，多带一列面号，
    这样每个镜像点都能追回它落在**哪个面**上。
    """
    pts, ids = [], []
    for fid in face_ids:
        f = faces[fid - 1]
        idx = [i - 1 for i in f]
        if len(idx) < 3:
            continue
        p = V[idx]
        for k in range(1, len(idx) - 1):
            tri = np.stack([p[0], p[k], p[k + 1]])
            area = float(np.linalg.norm(np.cross(tri[1] - tri[0], tri[2] - tri[0])) * 0.5)
            n = int(max(1, round(area / (spacing_mm ** 2))))
            n = min(n, 200)
            cnt, j = 0, 1
            while cnt < n:
                row = []
                for i in range(j + 1):
                    u = i / j
                    for m in range(j - i + 1):
                        v = m / j
                        row.append(tri[0] * (1 - u - v) + tri[1] * u + tri[2] * v)
                pts.extend(row)
                ids.extend([fid] * len(row))
                cnt += len(row)
                j += 1
    P = np.asarray(pts, dtype=np.float64).reshape(-1, 3)
    I = np.asarray(ids, dtype=int)
    if len(P) > cap:
        keep = np.random.default_rng(11).choice(len(P), cap, replace=False)
        P, I = P[keep], I[keep]
    return P, I


def build_missing_candidates(obj, selected_face_ids, band=BAND_DEFAULT, tol_mm=TOL_MM,
                             spacing_mm=1.2):
    """返回候选面集与统计。selected_face_ids 为 1-based 面号。"""
    nv, (xs, ys, zs), faces, _remap, _nq = load_obj_faces(obj)
    V = np.stack([xs, ys, zs], axis=1) * 1000.0
    up_i, side_i, info = S.infer_side_axis(V, faces)
    if side_i is None:
        raise SystemExit(f"左右轴歧义（span_ratio={info['span_ratio']}），拒跑：{info}")
    mid = S.side_mid(V, side_i)
    cen, area = S._face_centroid_area(V, faces)

    in_band = (cen[:, up_i] >= band[0]) & (cen[:, up_i] < band[1])
    left_mask = in_band & (cen[:, side_i] < mid)
    right_mask = in_band & (cen[:, side_i] >= mid)

    bad = [int(s_) for s_ in selected_face_ids if not (1 <= int(s_) <= len(faces))]
    if bad:
        raise SystemExit(f"面号越界：{bad[:5]}（1..{len(faces)}），疑似 override 与资产不匹配")
    sel = np.zeros(len(faces), dtype=bool)
    sel[np.asarray(sorted(set(int(s) for s in selected_face_ids)), dtype=int) - 1] = True

    left_sel = np.nonzero(left_mask & sel)[0] + 1
    left_unsel = np.nonzero(left_mask & ~sel)[0] + 1
    right_sel = np.nonzero(right_mask & sel)[0] + 1
    right_faces = np.nonzero(right_mask)[0] + 1

    P_left, I_left = surface_samples_with_face(V, faces, left_sel, spacing_mm)
    if len(P_left) == 0:
        raise SystemExit("左侧在该带没有已选面，无从镜像")
    P_left = P_left.copy()
    P_left[:, side_i] = 2.0 * mid - P_left[:, side_i]      # 镜像到右半

    P_right, I_right = surface_samples_with_face(V, faces, right_faces, spacing_mm)
    from scipy.spatial import cKDTree
    tree = cKDTree(P_right)
    dist, nn = tree.query(P_left, k=1)
    hit_face = I_right[nn]

    near = dist <= tol_mm
    support = {}
    dmin = {}
    sources = {}
    for f, d, ok, src in zip(hit_face, dist, near, I_left):
        if not ok:
            continue
        f = int(f)
        support[f] = support.get(f, 0) + 1
        dmin[f] = min(dmin.get(f, 1e9), float(d))
        sources.setdefault(f, set()).add(int(src))

    cand = sorted(f for f in support if f not in set(int(x) for x in right_sel))
    # 多对一：一个右侧面被多个左侧面（或超过 50 个镜像点）命中 → 单独保留歧义
    # 判据只用「单面吞下 ≥50 个镜像点」：蕾娜左 527 / 右 1111 面，两侧网格密度不同，
    # mirror_source_count≥3 只是采样密度差，不能当冲突用，故如实列数供人工看。
    multi = {f: support[f] for f in support if support[f] >= 50}

    unmatched_pts = int((~near).sum())
    left_sel_area = float(area[left_sel - 1].sum())
    # 每点权 = 所在面面积 / 该面采样点数：这样「命中面积」不会被整面面积抬高
    uniq, cnt = np.unique(I_left, return_counts=True)
    per_pt = {int(f): float(area[f - 1]) / c for f, c in zip(uniq, cnt)}
    w = np.array([per_pt[int(f)] for f in I_left])
    matched_area = float(w[near].sum())

    rep = {
        "candidate_set_label": "RIGHT_SIDE_UNSELECTED_MIRROR_CANDIDATES",
        "candidate_set_label_zh": "右侧未选中的镜像对应候选面",
        "asset": repo_rel(obj),
        "source_sha256": sha256_of(obj),
        "band_mm": list(band),
        "side_axis": "xyz"[side_i],
        "up_axis": "xyz"[up_i],
        "axis": info,
        "side_mid_mm": round(mid, 1),
        "match_tolerance_mm": tol_mm,
        "sample_spacing_mm": spacing_mm,
        "counts": {
            "left_selected": int(len(left_sel)),
            "left_unselected": int(len(left_unsel)),
            "right_selected": int(len(right_sel)),
            "right_total": int(len(right_faces)),
            "candidates": len(cand),
        },
        "left_selected_area_mm2": round(left_sel_area, 1),
        "matched_area_mm2": round(matched_area, 1),
        "matched_area_frac": round(matched_area / max(left_sel_area, 1e-9), 3),
        "unmatched_point_frac": round(float(unmatched_pts) / max(1, len(P_left)), 3),
        "match_distance": {
            "p50": round(float(np.percentile(dist, 50)), 2),
            "p95": round(float(np.percentile(dist, 95)), 2),
            "max": round(float(dist.max()), 2),
        },
        "multi_to_one_faces": len([f for f in cand if f in multi]),
        # 口径对齐：这几个数必须在报告里都能查，避免「402 vs 374」这类同一概念两个数
        "support_stats": {
            "hit_faces": int(len(support)),
            "hit_faces_source_count_ge3": int(sum(1 for f in support if len(sources[f]) >= 3)),
            "candidate_faces_source_count_ge3": int(sum(1 for f in cand if len(sources[f]) >= 3)),
            "candidate_faces_in_v2": int(sum(1 for f in cand if sel[f - 1])),
        },
        "manifest_columns": ["face_id", "height_band", "side", "mirror_match_face_ids",
                             "match_distance_mm", "is_multi_to_one", "current_v2_membership"],
        "candidates_detail": [
            {"face_id": f, "support_points": support[f], "min_dist_mm": round(dmin[f], 2),
             "area_mm2": round(float(area[f - 1]), 1),
             "height_mm": round(float(cen[f - 1, up_i]), 1),
             "side": "right" if cen[f - 1, side_i] >= mid else "left",
             "mirror_source_face_ids": sorted(sources[f]),
             "mirror_source_count": len(sources[f]),
             "is_multi_to_one": bool(support[f] >= 50),
             "current_v2_membership": bool(sel[f - 1])}
            for f in cand
        ],
        "candidate_face_ids": cand,
        "note": "候选不是「缺失面」：右侧几何存在，缺的是 v2 选区覆盖。候选只表示"
                "「左侧镜像过去落在这些右侧面上」；含踝部以上腿部面，须逐面分类。"
                "3.5mm 是候选对应阈值，不是认领阈值，也不构成鞋口边界。",
    }
    return rep


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 2:
        print(__doc__)
        return 2
    obj, sel_path = argv[0], argv[1]
    tol = float(argv[argv.index("--tol") + 1]) if "--tol" in argv else TOL_MM
    band = BAND_DEFAULT
    if "--band" in argv:
        a, b = argv[argv.index("--band") + 1].split("-")
        band = (float(a), float(b))
    ov = read_json(Path(sel_path))
    ids = ov.get("selected_face_ids") or ov.get("selected") or []
    rep = build_missing_candidates(obj, ids, band=band, tol_mm=tol)
    c = rep["counts"]
    print(f"[UNSEL] {rep['asset']} · 带 {rep['band_mm'][0]:.0f}–{rep['band_mm'][1]:.0f}mm "
          f"· 左右轴 {rep['side_axis']} · 候选 {c['candidates']} 面")
    print(f"       左选 {c['left_selected']} / 右选 {c['right_selected']} / 右总 {c['right_total']}"
          f" · 未匹配点 {rep['unmatched_point_frac']:.1%}"
          f" · 距离 p50 {rep['match_distance']['p50']} / p95 {rep['match_distance']['p95']} mm")
    if "--out" in argv:
        out = argv[argv.index("--out") + 1]
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text(json.dumps(rep, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"[out] {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())