# -*- coding: utf-8 -*-
"""uv_minimal_repair.py — 原 UV 最小干预修复原型（P0）。

原则：锁定未受影响的 chart/面，不整图重排、不拆分合法 chart；只处理
  1) 整岛负向（按 bbox 内镜像回正，保持 UV 面积/形状）；
  2) 局部翻面 / 零面积面（仅把坏面脱离为独立小岛并用既有 make_positive_face_uv 修正）。
重叠不做全局拆分：交由 uv_policy 按用途容差记录 WARN/风险区域，避免为 0.05% 微重叠破坏 573 岛结构。

用法:
    python3 uv/uv_minimal_repair.py <in.obj> --out fixed.obj [--json out.json] [--res 2048]
"""
from __future__ import annotations
import argparse
import json
import os as _os
import sys as _sys
import numpy as np

_R = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _R)
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

from proc_io import write_json  # noqa: E402
from uv import uv_legalize as LG  # noqa: E402
from uv import uv_injectivity as inj  # noqa: E402
from uv import uv_policy as POL  # noqa: E402
from uv import uv_weld_view as WV  # noqa: E402


def _face_degenerate(VT, F, FT, fi, zero_tol):
    ft = [int(t) for t in FT[int(fi)]]
    if len(ft) < 3:
        return True
    pts = np.asarray(VT, float)[ft]
    if abs(_polygon_signed_area(pts)) <= zero_tol:
        return True
    a0 = pts[0]
    for k in range(1, len(pts) - 1):
        a2 = (pts[k, 0] - a0[0]) * (pts[k + 1, 1] - a0[1]) - (pts[k, 1] - a0[1]) * (pts[k + 1, 0] - a0[0])
        if abs(0.5 * a2) <= zero_tol:
            return True
    return False


def _polygon_signed_area(pts):
    x = pts[:, 0]; y = pts[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _fan_positive(pts, tol=1e-16):
    a0 = pts[0]
    for k in range(1, len(pts) - 1):
        a2 = (pts[k, 0] - a0[0]) * (pts[k + 1, 1] - a0[1]) - (pts[k, 1] - a0[1]) * (pts[k + 1, 0] - a0[0])
        if a2 <= tol:
            return False
    return True


def _fix_polygon_uv(uv, target_area, area_tol=1e-12):
    """修单个三角/多边形面的 UV 方向或退化。返回 (pts_new, shift)。

    shift != 0 表示把该面的 F/FT 同步循环旋转 shift 个角点（保持 V->UV 对应与绕序，只换扇区三角化起点，
    用于凹多边形：从某顶点出扇会出现一个负面积三角形被审计记为翻面）。
    """
    pts = np.asarray(uv, float).copy()
    n = len(pts)
    if n < 3:
        return pts, 0
    s = _polygon_signed_area(pts)
    if abs(s) > max(area_tol, 1e-16):
        if s < 0:
            lo, hi = float(pts[:, 0].min()), float(pts[:, 0].max())
            if hi - lo > 1e-12:
                pts[:, 0] = lo + hi - pts[:, 0]
            else:
                lo, hi = float(pts[:, 1].min()), float(pts[:, 1].max())
                pts[:, 1] = lo + hi - pts[:, 1]
            if _polygon_signed_area(pts) <= 0:
                pts = pts[::-1].copy(); s = -s
        if _fan_positive(pts, tol=max(area_tol, 1e-16)):
            return pts, 0
        for shift in range(1, n):
            cand = np.roll(pts, -shift, axis=0)
            if _fan_positive(cand, tol=max(area_tol, 1e-16)):
                return cand, shift
    # 退化或无法用换扇区修好的凹多边形：围绕质心生成等面积正 n 边形（逆时针）
    c = pts.mean(0)
    ta = max(float(target_area), 1e-10)
    R = (2.0 * ta / (n * np.sin(2.0 * np.pi / n))) ** 0.5
    R = min(R, 0.01)  # 退化面原 UV 不可用：补一个不超过画布 1% 的小正 n 边形
    c = np.clip(c, R, 1.0 - R)
    ang = np.linspace(0.0, 2.0 * np.pi, n, endpoint=False)
    return np.stack([c[0] + R * np.cos(ang), c[1] + R * np.sin(ang)], axis=1), 0


def _face_area3(V, F, fi):
    fv = [int(x) for x in F[int(fi)]]
    if len(fv) < 3:
        return 0.0
    V = np.asarray(V, float); p0 = V[fv[0]]; a = 0.0
    for k in range(1, len(fv) - 1):
        a += 0.5 * float(np.linalg.norm(np.cross(V[fv[k]] - p0, V[fv[k + 1]] - p0)))
    return a


def minimal_repair_uv(V, VT, F, FT, *, res=2048, area_tol=1e-12, zero_tol=1e-12,
                      fix_neg_charts=True, fix_local_flips=True, fix_zero_area=True,
                      policy="existing_uv_repair", policy_overrides=None):
    """返回 dict(V, VT, FT, log, facts_before, facts_after, relations, policy_report)。"""
    V = np.asarray(V, float); VT = np.asarray(VT, float)
    F = np.asarray(F, dtype=object); FT = np.asarray(FT, dtype=object)
    facts0 = POL.measure_uv_facts(V, VT, F, FT, res=res, area_tol=area_tol, zero_tol=zero_tol)
    view0 = facts0["_view"]
    groups0 = view0["groups"]
    Vw = view0["Vw"]; Fw = view0["Fw"]; FTw = view0["FT_orig"]

    VT2 = np.array(VT, float, copy=True)
    mirrored = []
    if fix_neg_charts and facts0["whole_negative_charts"] > 0:
        VT2, mirrored = LG.canonicalize_whole_negative_charts(V, VT2, F, FT, groups=groups0)

    # 修坏面前重新建立视图（整岛回正只改 UV 坐标，不改拓扑分组）
    view = WV.weld_topology_view(V, VT2, F, FT, vertex_digits=4, uv_digits=4)
    Fw = view["Fw"]; FTw = view["FT_orig"]
    Vw = view["Vw"]
    groups = view["groups"]

    # 全局 UV/3D 面积尺度（用于给零面积面补一个合理目标面积）
    sum_uv = 0.0; sum_3d = 0.0
    for fi in range(len(F)):
        ft = [int(t) for t in FT[fi]]
        if len(ft) >= 3:
            pts = VT2[ft]
            for k in range(1, len(pts) - 1):
                sum_uv += 0.5 * abs((pts[k, 0] - pts[0, 0]) * (pts[k + 1, 1] - pts[0, 1])
                                    - (pts[k, 1] - pts[0, 1]) * (pts[k + 1, 0] - pts[0, 0]))
        sum_3d += _face_area3(V, F, fi)
    scale2 = (sum_uv / sum_3d) if sum_3d > 1e-18 else 1.0

    FT_list = [[int(t) for t in row] for row in FT]
    F_list = [[int(v) for v in row] for row in F]
    extra_vt = []
    fixed_faces = []
    for faces in groups:
        r = inj.audit_faces(Vw, VT2, Fw, FTw, faces, zero_tol=zero_tol, area_tol=area_tol,
                            include_pairs=False, compute_overlaps=False)
        bad = set()
        if fix_local_flips:
            bad.update(int(x) for x in r.get("canonical_flipped_face_ids", []))
        if fix_zero_area:
            for fi in faces:
                if _face_degenerate(VT2, F, FT_list, fi, zero_tol):
                    bad.add(int(fi))
        for fi in sorted(bad):
            ft = [int(t) for t in FT_list[fi]]
            if len(ft) < 3:
                continue
            uv = VT2[ft]
            a3 = _face_area3(V, F, fi)
            tgt = max(1e-10, a3 * scale2)
            uv_new, shift = _fix_polygon_uv(uv, target_area=tgt, area_tol=max(area_tol, zero_tol))
            base = len(VT2) + len(extra_vt)
            extra_vt.extend(uv_new.tolist())
            if shift:
                F_list[fi] = F_list[fi][shift:] + F_list[fi][:shift]
            FT_list[fi] = [base + k for k in range(len(ft))]
            fixed_faces.append(dict(face=int(fi), reason="flip" if int(fi) in set(r.get("canonical_flipped_face_ids", [])) else "degenerate",
                                    uv_before=[[round(float(x), 6), round(float(y), 6)] for x, y in uv],
                                    uv_after=[[round(float(x), 6), round(float(y), 6)] for x, y in uv_new]))
    if extra_vt:
        VT2 = np.vstack([VT2, np.asarray(extra_vt, float)])
    FT2 = np.array(FT_list, dtype=object)
    F2 = np.array(F_list, dtype=object)

    facts1 = POL.measure_uv_facts(V, VT2, F2, FT2, res=res, area_tol=area_tol, zero_tol=zero_tol)
    rel = POL.classify_uv_relations(facts1)
    rep = POL.evaluate_uv_policy(facts1, rel, policy=policy, res=res, **(policy_overrides or {}))
    log = dict(
        res=int(res), area_tol=float(area_tol), zero_tol=float(zero_tol),
        charts_before=int(facts0["charts"]), charts_after=int(facts1["charts"]),
        charts_delta=int(facts1["charts"] - facts0["charts"]),
        mirrored_charts=int(len(mirrored)), fixed_faces=int(len(fixed_faces)),
        fixed_flip_faces=int(sum(1 for x in fixed_faces if x["reason"] == "flip")),
        fixed_degenerate_faces=int(sum(1 for x in fixed_faces if x["reason"] == "degenerate")),
        policy=policy, verdict=rep["verdict"],
        residual_self_overlap_px=round(float(facts1["self_overlap_area"] * res * res), 2),
        fixed_face_details=fixed_faces[:20],
        note="只修整岛负向+局部翻面/零面积坏面；未整图重排、未拆分合法 chart；重叠作为风险区域保留。",
    )
    return dict(V=V, VT=VT2, F=F2, FT=FT2, log=log,
                facts_before=facts0["_facts_public"], facts_after=facts1["_facts_public"],
                relations=rel, policy_report=rep)


def main(argv=None):
    ap = argparse.ArgumentParser(description="原 UV 最小干预修复（不整图重排）")
    ap.add_argument("obj")
    ap.add_argument("--out", default="", help="输出修复后 OBJ（不填则不写）")
    ap.add_argument("--json", default="")
    ap.add_argument("--res", type=int, default=2048)
    ap.add_argument("--policy", default="existing_uv_repair", choices=sorted(POL.POLICIES))
    ap.add_argument("--self-overlap-budget-px", type=float, default=None)
    a = ap.parse_args(argv)
    from uv import uv_semantic_core as core
    V, VT, F, FT = core.load_obj(a.obj)
    ov = {}
    if a.self_overlap_budget_px is not None:
        ov["self_overlap_px_budget"] = float(a.self_overlap_budget_px)
    r = minimal_repair_uv(V, VT, F, FT, res=a.res, policy=a.policy, policy_overrides=ov)
    if a.out:
        LG.write_uv_obj(a.out, r["V"], r["VT"], r["F"], r["FT"])
    if a.json:
        write_json(a.json, dict(log=r["log"], facts_before=r["facts_before"],
                                facts_after=r["facts_after"], relations=r["relations"],
                                policy_report=r["policy_report"]))
    L = r["log"]
    print("UVMIN %s charts %d->%d mirrored=%d fixed_faces=%d (flip=%d deg=%d) verdict=%s residual_self_px=%.1f" % (
        _os.path.basename(a.obj), L["charts_before"], L["charts_after"], L["mirrored_charts"],
        L["fixed_faces"], L["fixed_flip_faces"], L["fixed_degenerate_faces"], L["verdict"],
        L["residual_self_overlap_px"]))
    return 0 if L["verdict"] == "PASS" else (2 if L["verdict"] == "WARN" else 1)


if __name__ == "__main__":
    raise SystemExit(main())
