# -*- coding: utf-8 -*-
"""uv_minimal_repair.py — 原 UV 最小干预修复原型（P0）。

原则：锁定未受影响的 chart/面，不整图重排、不拆分合法 chart；只处理
  1) 整岛负向（按 bbox 内镜像回正，保持 UV 面积/形状）；
  2) 局部翻面 / 零面积面（仅把坏面脱离为独立小岛并用既有 make_positive_face_uv 修正）。
重叠不做全局拆分：交由 uv_policy 按用途容差记录 WARN/风险区域，避免为 0.05% 微重叠破坏 573 岛结构。

用法:
    python3 tools/uv/uv_minimal_repair.py <in.obj> --out fixed.obj [--json out.json] [--res 2048]
"""
from __future__ import annotations
import argparse
import json
import os as _os
import numpy as np

from proc_io import write_json  # noqa: E402
from core import uv_legalize as LG  # noqa: E402
from core import uv_injectivity as inj  # noqa: E402
from core import uv_params as _uv_params  # noqa: E402
from core import uv_policy as POL  # noqa: E402
from core import uv_weld_view as WV  # noqa: E402
from core import uv_geom as _geom  # noqa: E402
from core.uv_relax_local import (  # noqa: F401
    _tri_signed2, _chart_face_edges, _RELAX_DEFAULTS, normalize_relax_params,
    _RELAX_STEPS, _RELAX_DIRS, _relax_bbox, _relax_bbox_hits, _build_relax_chart,
    _best_relax_move, _run_relax_sweeps, _finalize_relax_chart, relax_self_overlaps,
)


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
    """多边形有符号面积单源：uv_geom.polygon_signed_area。"""
    return _geom.polygon_signed_area(pts)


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



def _chart_bbox(VT, F, FT, faces):
    ids = sorted({int(t) for fi in faces for t in FT[int(fi)]})
    pts = VT[ids]
    return float(pts[:, 0].min()), float(pts[:, 1].min()), float(pts[:, 0].max()), float(pts[:, 1].max())


def _bbox_hit(a, b, eps=1e-12):
    return not (a[2] <= b[0] + eps or b[2] <= a[0] + eps or a[3] <= b[1] + eps or b[3] <= a[1] + eps)


def _collides_target(VT, F, FT, groups, target, boxes=None, area_tol=1e-12):
    """target chart 是否与任何其他 chart 有正面积重叠（bbox 预筛 + 精确 SAT）。"""
    if boxes is None:
        boxes = [_chart_bbox(VT, F, FT, g) for g in groups]
    tb = boxes[target]
    ta = LG._chart_tris(VT, F, FT, groups[target])
    for oc, g in enumerate(groups):
        if oc == target or not _bbox_hit(tb, boxes[oc]):
            continue
        tc = LG._chart_tris(VT, F, FT, g)
        n, _s = LG._pair_overlap(ta, tc, area_tol=area_tol)
        if n:
            return True
    return False


def _local_nudge_chart(VT, F, FT, groups, target, res=2048, max_px=16, area_tol=1e-12,
                       allow_shrink=True):
    """局部顶点松弛第一阶段：小尺寸平移/微缩目标 chart，只做几像素级改动并全图精确避碰。"""
    VT = np.array(VT, float, copy=True)
    ids = sorted({int(t) for fi in groups[target] for t in FT[int(fi)]})
    pts = VT[ids]
    orig = pts.copy()
    boxes0 = [_chart_bbox(VT, F, FT, g) for g in groups]
    bb = boxes0[target]
    dirs = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    for r in range(1, int(max_px) + 1):
        for dx, dy in sorted(dirs, key=lambda d: d[0] * d[0] + d[1] * d[1]):
            du, dv = dx * r / float(res), dy * r / float(res)
            if bb[0] + du < -1e-12 or bb[1] + dv < -1e-12 or bb[2] + du > 1.0 + 1e-12 or bb[3] + dv > 1.0 + 1e-12:
                continue
            VT[ids] = orig + np.array([du, dv])
            boxes = list(boxes0)
            boxes[target] = (bb[0] + du, bb[1] + dv, bb[2] + du, bb[3] + dv)
            if not _collides_target(VT, F, FT, groups, target, boxes=boxes, area_tol=area_tol):
                return VT, dict(action="relocate", target=int(target), delta=[float(du), float(dv)],
                                max_px_used=int(r), source="phase2_local_nudge")
    # 平移无解：局部微缩（保持质心；保证在画布内且不碰其他 chart）
    if not allow_shrink:
        VT[ids] = orig
        return VT, None
    ctr = orig.mean(0)
    for sc in (0.999, 0.995, 0.99, 0.98, 0.96, 0.94, 0.92, 0.9):
        cand = ctr + (orig - ctr) * sc
        if cand[:, 0].min() < -1e-12 or cand[:, 1].min() < -1e-12 or cand[:, 0].max() > 1.0 + 1e-12 or cand[:, 1].max() > 1.0 + 1e-12:
            continue
        VT[ids] = cand
        boxes = list(boxes0)
        cp = VT[ids]
        boxes[target] = (float(cp[:, 0].min()), float(cp[:, 1].min()), float(cp[:, 0].max()), float(cp[:, 1].max()))
        if not _collides_target(VT, F, FT, groups, target, boxes=boxes, area_tol=area_tol):
            return VT, dict(action="shrink", target=int(target), factor=float(sc),
                            max_px_used=0, source="phase2_local_shrink")
    VT[ids] = orig
    return VT, None

_MINIMAL_REPAIR_DEFAULTS = {
    "res": 2048, "area_tol": 1e-12, "zero_tol": 1e-12,
    "fix_neg_charts": True, "fix_local_flips": True, "fix_zero_area": True,
    "fix_cross_overlaps": True, "max_nudge_px": 16,
    "relax_self_ring": None, "max_relax_sweeps": 8, "max_relax_move_px": 2.0,
    "policy": "existing_uv_repair", "policy_overrides": None,
}


normalize_minimal_repair_params = _uv_params.make_param_normalizer(
    _MINIMAL_REPAIR_DEFAULTS, "minimal_repair_uv")


def _repair_local_bad_faces(ctx, VT2, cfg):
    """修局部翻面/零面积面：拆出坏面独立 VT，保留其余面与合法 chart。"""
    V, F, F_list, FT_list, groups, Vw, Fw, FTw, scale2 = ctx
    zero_tol, area_tol = cfg["zero_tol"], cfg["area_tol"]
    extra_vt = []
    fixed_faces = []
    for faces in groups:
        r = inj.audit_faces(Vw, VT2, Fw, FTw, faces, zero_tol=zero_tol, area_tol=area_tol,
                            include_pairs=False, compute_overlaps=False)
        bad = set()
        if cfg["fix_local_flips"]:
            bad.update(int(x) for x in r.get("canonical_flipped_face_ids", []))
        if cfg["fix_zero_area"]:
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
    return VT2, fixed_faces


def _repair_unknown_cross_overlaps(ctx, cfg):
    """第二阶段：只处理策略判为 resolve_conflict 的未知跨岛重叠。"""
    V, VT2, F2, FT2, groups, rep_mid = ctx
    if not cfg["fix_cross_overlaps"]:
        return VT2, [], [], groups
    res, area_tol, max_nudge_px = cfg["res"], cfg["area_tol"], cfg["max_nudge_px"]
    overlap_fixes = []
    overlap_unresolved = []
    targets = []
    for d in rep_mid.get("defects", []):
        if d.get("kind") == "unknown_overlap" and d.get("action") == "resolve_conflict" and len(d.get("charts") or []) == 2:
            a, b = int(d["charts"][0]), int(d["charts"][1])
            targets.append((a, b))
    if targets:
        view2 = WV.weld_topology_view(V, VT2, F2, FT2, vertex_digits=4, uv_digits=4)
        groups2 = view2["groups"]
        for a, b in targets:
            if a >= len(groups2) or b >= len(groups2):
                continue
            # 先试无损小位移（两个方向都试），再试局部微缩；保护其余 chart 不动
            def _area(c):
                bb = _chart_bbox(VT2, F2, FT2, groups2[c]); return (bb[2] - bb[0]) * (bb[3] - bb[1])
            order = sorted([a, b], key=lambda c: (len(groups2[c]), _area(c)))
            fixed = False
            for allow_shrink in (False, True):
                for tgt in order:
                    VT_try, fix = _local_nudge_chart(VT2, F2, FT2, groups2, tgt, res=res,
                                                     max_px=max_nudge_px, area_tol=area_tol,
                                                     allow_shrink=allow_shrink)
                    if fix is None:
                        continue
                    boxes = [_chart_bbox(VT_try, F2, FT2, g) for g in groups2]
                    if not _collides_target(VT_try, F2, FT2, groups2, tgt, boxes=boxes, area_tol=area_tol):
                        VT2 = VT_try
                        fix["pair"] = [a, b]
                        overlap_fixes.append(fix)
                        fixed = True
                        break
                if fixed:
                    break
            if fixed:
                continue
            overlap_unresolved.append(dict(pair=[a, b], detail="局部平移/微缩无解，保留风险待约束重展或拆岛"))
        if overlap_fixes:
            view3 = WV.weld_topology_view(V, VT2, F2, FT2, vertex_digits=4, uv_digits=4)
            groups = view3["groups"]
    return VT2, overlap_fixes, overlap_unresolved, groups


def minimal_repair_uv(V, VT, F, FT, params=None, **overrides):
    """返回 dict(V, VT, FT, log, facts_before, facts_after, relations, policy_report)。

    params 可传配置映射，关键字覆盖项仍兼容旧调用（由 normalize_minimal_repair_params 校验）。
    """
    cfg = normalize_minimal_repair_params(params, **overrides)
    res, area_tol, zero_tol = cfg["res"], cfg["area_tol"], cfg["zero_tol"]
    policy, policy_overrides = cfg["policy"], cfg["policy_overrides"]
    V = np.asarray(V, float); VT = np.asarray(VT, float)
    F = np.asarray(F, dtype=object); FT = np.asarray(FT, dtype=object)
    facts0 = POL.measure_uv_facts(V, VT, F, FT, res=res, area_tol=area_tol, zero_tol=zero_tol)
    view0 = facts0["_view"]
    groups0 = view0["groups"]

    VT2 = np.array(VT, float, copy=True)
    mirrored = []
    if cfg["fix_neg_charts"] and facts0["whole_negative_charts"] > 0:
        VT2, mirrored = LG.canonicalize_whole_negative_charts(V, VT2, F, FT, groups=groups0)

    # 修坏面前重新建立视图（整岛回正只改 UV 坐标，不改拓扑分组）
    view = WV.weld_topology_view(V, VT2, F, FT, vertex_digits=4, uv_digits=4)
    Fw = view["Fw"]; FTw = view["FT_orig"]; Vw = view["Vw"]; groups = view["groups"]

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
    VT2, fixed_faces = _repair_local_bad_faces(
        (V, F, F_list, FT_list, groups, Vw, Fw, FTw, scale2), VT2, cfg)
    FT2 = np.array(FT_list, dtype=object)
    F2 = np.array(F_list, dtype=object)

    facts_mid = POL.measure_uv_facts(V, VT2, F2, FT2, res=res, area_tol=area_tol, zero_tol=zero_tol)
    rel_mid = POL.classify_uv_relations(facts_mid)
    rep_mid = POL.evaluate_uv_policy(facts_mid, rel_mid, policy=policy, res=res, **(policy_overrides or {}))
    VT2, overlap_fixes, overlap_unresolved, groups = _repair_unknown_cross_overlaps(
        (V, VT2, F2, FT2, groups, rep_mid), cfg)

    relax_log = None
    if cfg["relax_self_ring"] is not None:
        # 第三阶段（可选）：约束局部 UV 松弛，只动重叠局部邻域，不新增岛
        VT2, relax_log = relax_self_overlaps(
            V, VT2, F2, FT2, res=res, ring=int(cfg["relax_self_ring"]),
            max_sweeps=cfg["max_relax_sweeps"], max_move_px=cfg["max_relax_move_px"],
            area_tol=area_tol, zero_tol=zero_tol)
        view4 = WV.weld_topology_view(V, VT2, F2, FT2, vertex_digits=4, uv_digits=4)
        groups = view4["groups"]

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
        overlap_fixes=overlap_fixes, overlap_unresolved=overlap_unresolved,
        relax=relax_log,
        overlap_frac_self=round(float(facts1["self_overlap_area"]) / max(1e-18, sum(abs(LG._chart_signed_uv_area(VT2, F2, FT2, g)) for g in groups)), 8),
        residual_self_overlap_px=round(float(facts1["self_overlap_area"] * res * res), 2),
        residual_self_overlap_px_4k=round(float(facts1["self_overlap_area"] * 4096 * 4096), 2),
        residual_cross_overlap_px=round(float(facts1["cross_chart_area"] * res * res), 2),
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
    ap.add_argument("--no-cross-overlap-fix", action="store_true")
    ap.add_argument("--max-nudge-px", type=int, default=16)
    ap.add_argument("--relax-ring", type=int, default=None, choices=[0, 1, 2, 3],
                    help="可选：对残余自交做受约束局部松弛（0=仅重叠顶点 1/2=环邻域 3=整 chart 内部锁边界）")
    ap.add_argument("--max-relax-sweeps", type=int, default=8)
    ap.add_argument("--max-relax-move-px", type=float, default=2.0)
    a = ap.parse_args(argv)
    from core.cli import require_input_file
    if not require_input_file(a.obj, "输入 OBJ"):
        return 2
    from core import uv_semantic_core as core
    V, VT, F, FT = core.load_obj(a.obj)
    ov = {}
    if a.self_overlap_budget_px is not None:
        ov["self_overlap_px_budget"] = float(a.self_overlap_budget_px)
    r = minimal_repair_uv(V, VT, F, FT, res=a.res, policy=a.policy, policy_overrides=ov,
                          fix_cross_overlaps=not a.no_cross_overlap_fix, max_nudge_px=a.max_nudge_px,
                          relax_self_ring=a.relax_ring, max_relax_sweeps=a.max_relax_sweeps,
                          max_relax_move_px=a.max_relax_move_px)
    if a.out:
        LG.write_uv_obj_preserving(a.obj, a.out, r["V"], r["VT"], r["F"], r["FT"], V, F)
    if a.json:
        write_json(a.json, dict(log=r["log"], facts_before=r["facts_before"],
                                facts_after=r["facts_after"], relations=r["relations"],
                                policy_report=r["policy_report"]))
    L = r["log"]
    print("UVMIN %s charts %d->%d mirrored=%d fixed_faces=%d (flip=%d deg=%d) overlap_fixes=%d unresolved=%d verdict=%s residual_self_px=%.1f residual_cross_px=%.2f" % (
        _os.path.basename(a.obj), L["charts_before"], L["charts_after"], L["mirrored_charts"],
        L["fixed_faces"], L["fixed_flip_faces"], L["fixed_degenerate_faces"], len(L.get("overlap_fixes", [])),
        len(L.get("overlap_unresolved", [])), L["verdict"], L["residual_self_overlap_px"],
        L.get("residual_cross_overlap_px", 0.0)))
    return 0 if L["verdict"] == "PASS" else (2 if L["verdict"] == "WARN" else 1)


if __name__ == "__main__":
    raise SystemExit(main())
