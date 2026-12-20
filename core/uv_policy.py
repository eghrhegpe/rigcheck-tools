# -*- coding: utf-8 -*-
"""uv_policy.py — 把 UV 合法性拆成「事实 / 关系 / 用途判词」三层（P0）。

measure_uv_facts → classify_uv_relations → evaluate_uv_policy

设计动机（PMX 人工参考基线）：人工 UV 常有意镜像/堆叠对称部件，严格零重叠不是
通用合格线；同一份 UV 对「投影烘焙」和「UV 空间生成」的合法性要求不同。
本模块不改 UV 坐标，只给事实、关系分类与按下游用途的判词/风险区域。

用法:
    python3 tools/uv/uv_policy.py <asset.obj> [--policy bake_projection|uv_space_generation|existing_uv_repair]
        [--res 2048] [--area-tol 1e-12] [--json out.json]
退出码：0 PASS / 1 FAIL / 2 WARN
"""
from __future__ import annotations
import argparse
import collections
import json
import math
import os as _os
import numpy as np

from proc_io import write_json, ensure_utf8_stdio  # noqa: E402
from core import uv_injectivity as inj  # noqa: E402
from core import uv_legalize as LG  # noqa: E402
from core import uv_weld_view as WV  # noqa: E402
from core import uv_params as _uv_params  # noqa: E402

POLICIES = {
    # 投影 / 程序化烘焙：允许经几何证据验证的镜像/重复部件堆叠；微小未知重叠仅记风险
    "bake_projection": dict(
        allow_mirror_stack=True, allow_duplicate_stack=True, require_unique_texels=False,
        allow_whole_negative_chart=True, strict_out_of_canvas=True, udim_allowed=False,
        self_overlap_px_budget=16.0, unknown_overlap_px_per_pair=4.0, unknown_overlap_px_total=64.0,
    ),
    # UV 空间生成（扩散/逐岛操作）：需要独占纹素；整岛负向先回正；堆叠视为冲突
    "uv_space_generation": dict(
        allow_mirror_stack=False, allow_duplicate_stack=False, require_unique_texels=True,
        allow_whole_negative_chart=False, strict_out_of_canvas=True, udim_allowed=False,
        self_overlap_px_budget=4.0, unknown_overlap_px_per_pair=0.25, unknown_overlap_px_total=8.0,
    ),
    # 已有 UV 最小干预修复评估：容忍小风险并输出风险区域，不强迫零重叠
    "existing_uv_repair": dict(
        allow_mirror_stack=True, allow_duplicate_stack=True, require_unique_texels=False,
        allow_whole_negative_chart=True, strict_out_of_canvas=True, udim_allowed=False,
        self_overlap_px_budget=64.0, unknown_overlap_px_per_pair=16.0, unknown_overlap_px_total=256.0,
    ),
}


def _public(d):
    return {k: v for k, v in d.items() if not str(k).startswith("_")}


def _chart_area3(Vw, Fw, faces):
    area = 0.0
    for fi in faces:
        f = [int(x) for x in Fw[int(fi)]]
        if len(f) < 3:
            continue
        p0 = Vw[f[0]]
        for k in range(1, len(f) - 1):
            area += 0.5 * float(np.linalg.norm(np.cross(Vw[f[k]] - p0, Vw[f[k + 1]] - p0)))
    return area


def _chart_points(Vw, Fw, faces, max_pts=400):
    ids = sorted({int(v) for fi in faces for v in Fw[int(fi)]})
    if not ids:
        return np.zeros((0, 3), float)
    P = np.asarray(Vw[ids], float)
    if len(P) > max_pts:
        sel = np.linspace(0, len(P) - 1, max_pts).round().astype(int)
        P = P[sel]
    return P


def _chamfer(P, Q):
    if len(P) == 0 or len(Q) == 0:
        return float("inf")
    try:
        from scipy.spatial import cKDTree
    except Exception:
        # 无 scipy 时退化为精确最近点距离（样本最多 400 点，足够测试）
        def dmax(A, B):
            d = ((A[:, None, :] - B[None, :, :]) ** 2).sum(-1).min(axis=1)
            return float(np.sqrt(d.max()))
        return max(dmax(P, Q), dmax(Q, P))
    tq = cKDTree(Q); tp = cKDTree(P)
    return float(max(tq.query(P, k=1)[0].max(), tp.query(Q, k=1)[0].max()))


def _geometry_relation(P, Q, *, tol_frac=0.02):
    """判断两 chart 三维几何是否镜像对或平移重复件。返回 (kind, evidence) 或 (None, evidence)。"""
    ev = {}
    if len(P) < 3 or len(Q) < 3:
        return None, ev
    extP = P.max(0) - P.min(0); extQ = Q.max(0) - Q.min(0)
    diag = float(np.linalg.norm(np.concatenate([extP, extQ])))
    if diag <= 1e-12:
        return None, ev
    aP = 0.0; aQ = 0.0
    # 3D 面积用顶点近似不可靠；用 bbox 体积+点集尺度作为形状一致性代理
    ctrP = P.mean(0); ctrQ = Q.mean(0)
    # 1) 平移重复：按质心对齐
    trans = ctrQ - ctrP
    ch_dup = _chamfer(P + trans, Q)
    ev["duplicate_chamfer_rel"] = ch_dup / diag
    ev["dup_bbox_rel"] = float(np.linalg.norm(np.sort(extP) - np.sort(extQ)) / max(np.linalg.norm(extQ), 1e-12))
    if ch_dup <= tol_frac * diag and ev["dup_bbox_rel"] <= tol_frac:
        return "duplicate", ev
    # 2) 镜像：尝试三个轴，镜像面分别取「质心中面」与坐标平面 0（模型对称面常用 x=0）
    best = (float("inf"), None)
    ctr_mid = 0.5 * (ctrP + ctrQ)
    for axis in (0, 1, 2):
        for plane in (float(ctr_mid[axis]), 0.0, float(0.5 * (ctrP[axis] + ctrQ[axis]))):
            Pm = P.copy()
            Pm[:, axis] = 2.0 * plane - Pm[:, axis]
            ch = _chamfer(Pm, Q)
            if ch < best[0]:
                best = (ch, (axis, plane))
    ev["mirror_chamfer_rel"] = best[0] / diag
    if best[0] <= tol_frac * diag:
        ev["mirror_axis"] = int(best[1][0]); ev["mirror_plane"] = float(best[1][1])
        return "mirror", ev
    # 3) 旋转/尺度相似（PCA 帧 + 轴置换与符号枚举，最多 48 种正交映射），用于识别旋转复用件
    try:
        cP = P - ctrP; cQ = Q - ctrQ
        rP = float(np.sqrt(np.mean(np.sum(cP * cP, axis=1))))
        rQ = float(np.sqrt(np.mean(np.sum(cQ * cQ, axis=1))))
        if rP > 1e-12 and rQ > 1e-12:
            Pn = cP / rP; Qn = cQ / rQ
            _, U = np.linalg.eigh(Pn.T @ Pn)
            _, Vb = np.linalg.eigh(Qn.T @ Qn)
            best_sim = (float("inf"), None, None)
            import itertools
            for perm in itertools.permutations((0, 1, 2)):
                Vp = Vb[:, perm]
                for signs in itertools.product((1.0, -1.0), repeat=3):
                    Rm = Vp @ np.diag(signs) @ U.T
                    ch = _chamfer(Pn @ Rm.T, Qn) * rQ
                    if ch < best_sim[0]:
                        best_sim = (ch, float(np.linalg.det(Rm)), Rm)
            ev["similarity_chamfer_rel"] = best_sim[0] / diag
            ev["scale_ratio"] = round(rQ / rP, 5)
            ev["similarity_det"] = round(best_sim[1], 3)
            if best_sim[0] <= tol_frac * diag and abs(rQ / rP - 1.0) <= 0.10:
                ev["transform"] = "rotation" if best_sim[1] > 0 else "rotation_reflection"
                return ("duplicate" if best_sim[1] > 0 else "mirror"), ev
    except (ValueError, np.linalg.LinAlgError):
        return None, ev
    return None, ev


def measure_uv_facts(V, VT, F, FT, *, res=2048, area_tol=1e-12, zero_tol=1e-12,
                     vertex_digits=4, uv_digits=4):
    """第一层：只记录几何/UV 事实，不判合法性。默认走统一焊接拓扑视图。"""
    V = np.asarray(V, float); VT = np.asarray(VT, float)
    view = WV.weld_topology_view(V, VT, F, FT, vertex_digits=vertex_digits, uv_digits=uv_digits)
    Vw, Fw, groups = view["Vw"], view["Fw"], view["groups"]
    # 审计用原始精度的 FT/VT（只做三维顶点虚拟焊，不量化/合并 UV 角点），避免 UV 量化改变退化/翻面读数
    VTw = VT; FTw = view["FT_orig"]

    nonfinite_uv_verts = int((~np.isfinite(VT)).any(axis=1).sum()) if len(VT) else 0
    nonfinite_v_verts = int((~np.isfinite(V)).any(axis=1).sum()) if len(V) else 0
    invalid_faces = 0
    out_faces = 0
    uv_min = [float("inf"), float("inf")]; uv_max = [float("-inf"), float("-inf")]
    for fi in range(len(F)):
        fv = [int(x) for x in F[fi]]; ft = [int(x) for x in FT[fi]]
        if len(fv) < 3 or len(ft) != len(fv) or any(t < 0 or t >= len(VT) for t in ft):
            invalid_faces += 1; continue
        if any(not np.all(np.isfinite(VT[int(t)])) for t in ft):
            invalid_faces += 1; continue
        u = VT[[int(t) for t in ft], 0]; v = VT[[int(t) for t in ft], 1]
        uv_min[0] = min(uv_min[0], float(u.min())); uv_min[1] = min(uv_min[1], float(v.min()))
        uv_max[0] = max(uv_max[0], float(u.max())); uv_max[1] = max(uv_max[1], float(v.max()))
        if u.min() < -1e-9 or u.max() > 1.0 + 1e-9 or v.min() < -1e-9 or v.max() > 1.0 + 1e-9:
            out_faces += 1
    if not len(F):
        uv_min = [0.0, 0.0]; uv_max = [0.0, 0.0]

    # 全图精确重叠（硬事实）+ 跨 chart 对（供关系分类）
    R = LG.whole_atlas_audit(Vw, VTw, Fw, FTw, zero_tol=zero_tol, area_tol=area_tol,
                             groups=groups, include_pairs=False)
    cross_pairs = []
    if len(groups) > 1:
        cross_pairs = LG.find_cross_chart_overlaps(VTw, Fw, FTw, groups=groups, area_tol=area_tol)
    cross_area = float(sum(float(a) for _ga, _gb, a in cross_pairs))

    # 逐 chart 事实：整岛负向 / 局部翻面 / 退化；负向整岛内的面不计入局部翻面
    neg_charts = []
    local_flips = 0
    local_deg = 0
    for ci, faces in enumerate(groups):
        signed = LG._chart_signed_uv_area(VTw, Fw, FTw, faces)
        r = inj.audit_faces(Vw, VTw, Fw, FTw, faces, zero_tol=zero_tol, area_tol=area_tol,
                            include_pairs=False, compute_overlaps=False)
        # 整岛负向判定用相对总|UV面积|的容差：净有向面积接近 0 的“正负抵消/对称折叠”chart
        # 不能因 float32 与六位小数导出的 ~1e-19 舍入差在 negative/局部翻面之间跳动。
        abs_area = float(r.get("total_abs_area", 0.0))
        neg_tol = max(float(zero_tol), 1e-9 * abs_area)
        if signed < -neg_tol:
            neg_charts.append(dict(chart=int(ci), signed_area=float(signed), faces=int(len(faces)),
                                   flipped_faces=int(r["canonical_flipped_faces"])))
            continue
        local_flips += int(r["canonical_flipped_faces"])
        local_deg += int(r["degenerate_triangles"])

    px = float(res) * float(res)
    facts = dict(
        res=int(res), area_tol=float(area_tol), zero_tol=float(zero_tol),
        n_vertices=int(view["n_orig_verts"]), n_welded_vertices=int(view["n_welded_verts"]),
        dup_vert_pct=round(view["dup_vert_pct"], 3),
        n_vt=int(view["n_orig_vt"]), n_compact_vt=int(view["n_compact_vt"]),
        charts=int(len(groups)), bad_charts=int(R["bad_charts"]),
        audit_legal=bool(R["audit_legal"]),
        nonfinite_vertices=nonfinite_v_verts, nonfinite_uv_vertices=nonfinite_uv_verts,
        invalid_faces=int(invalid_faces), zero_area=int(local_deg),
        flip_faces=int(local_flips), whole_negative_charts=int(len(neg_charts)),
        overlap_pairs=int(R["whole_pairs"]), overlap_area=float(R["whole_area"]),
        overlap_area_frac=float(R["whole_area"] / max(1e-18, sum(abs(LG._chart_signed_uv_area(VTw, Fw, FTw, g)) for g in groups))),
        overlap_px=float(R["whole_area"] * px),
        cross_chart_pairs=int(R["cross_chart_pairs"]), cross_chart_area=cross_area,
        cross_chart_px=cross_area * px,
        self_overlap_area=max(0.0, float(R["whole_area"]) - cross_area),
        out_of_canvas_faces=int(out_faces), uv_min=[round(float(x), 6) for x in uv_min],
        uv_max=[round(float(x), 6) for x in uv_max],
        degraded_scan=bool(R.get("whole_pairs", 0) >= 200000),
        _view=view, _VT=VT, _FT=FTw, _cross_pairs=cross_pairs, _neg_charts=neg_charts,
    )
    facts["_facts_public"] = _public(facts)
    return facts


def classify_uv_relations(facts, *, material_of_face=None, tol_frac=0.02):
    """第二层：把重叠/镜像关系归类为整岛负向、有意镜像/重复堆叠、未知冲突。"""
    view = facts["_view"]; Vw = view["Vw"]; Fw = view["Fw"]; FTw = facts["_FT"]; VTw = facts["_VT"]
    groups = view["groups"]
    mats = None
    if material_of_face is not None:
        mats = [str(x) if x is not None else None for x in material_of_face]

    def chart_material(ci):
        if mats is None:
            return None
        vals = {mats[int(fi)] for fi in groups[ci] if 0 <= int(fi) < len(mats) and mats[int(fi)] is not None}
        return vals

    # 跨 chart 重叠按 chart 对聚合（同一对可能多条三角对）
    agg = collections.OrderedDict()
    for ga, gb, ar in facts.get("_cross_pairs", []):
        a, b = (int(ga), int(gb)) if ga <= gb else (int(gb), int(ga))
        cur = agg.setdefault((a, b), dict(area=0.0, triangle_pairs=0))
        cur["area"] += float(ar); cur["triangle_pairs"] += 1
    px = float(facts["res"]) ** 2
    stacks = []
    for (a, b), info in agg.items():
        faces_a, faces_b = groups[a], groups[b]
        P = _chart_points(Vw, Fw, faces_a); Q = _chart_points(Vw, Fw, faces_b)
        geo, ev = _geometry_relation(P, Q, tol_frac=tol_frac)
        area3_a = _chart_area3(Vw, Fw, faces_a); area3_b = _chart_area3(Vw, Fw, faces_b)
        area_ratio = (max(area3_a, area3_b) / max(min(area3_a, area3_b), 1e-18)) if (area3_a > 0 and area3_b > 0) else float("inf")
        compat = "unknown"
        ma, mb = chart_material(a), chart_material(b)
        if ma is not None and mb is not None:
            compat = "same" if (ma & mb) else "different"
        uv_sa = LG._chart_signed_uv_area(VTw, Fw, FTw, faces_a)
        uv_sb = LG._chart_signed_uv_area(VTw, Fw, FTw, faces_b)
        uv_rel = "mirrored" if (uv_sa * uv_sb < 0) else "same"
        kind = "unknown_overlap"
        if geo == "mirror" and compat != "different" and area_ratio <= 1.05:
            kind = "intentional_mirror_stack"
        elif geo == "duplicate" and compat != "different" and area_ratio <= 1.05:
            kind = "intentional_duplicate_stack"
        stacks.append(dict(
            chart_a=int(a), chart_b=int(b), kind=kind,
            overlap_area=float(info["area"]), overlap_px=float(info["area"] * px),
            triangle_pairs=int(info["triangle_pairs"]),
            geometry=geo, texture_compatibility=compat, uv_relation=uv_rel,
            area3_ratio=round(float(area_ratio), 4) if math.isfinite(area_ratio) else None,
            evidence={k: (round(v, 5) if isinstance(v, float) else v) for k, v in ev.items()},
        ))
    counts = collections.Counter(s["kind"] for s in stacks)
    rel = dict(
        whole_negative_charts=list(facts.get("_neg_charts", [])),
        stacks=stacks,
        intentional_mirror_stacks=[s for s in stacks if s["kind"] == "intentional_mirror_stack"],
        intentional_duplicate_stacks=[s for s in stacks if s["kind"] == "intentional_duplicate_stack"],
        unknown_overlaps=[s for s in stacks if s["kind"] == "unknown_overlap"],
        counts=dict(counts),
    )
    return rel


def build_equivalence_groups(V, VT, F, FT, facts, relations, *, grid=512):
    """把已验证的镜像/重复堆叠 chart pair 聚成 UV 等价组，并统计实例数、最大堆叠深度、实际共享面积。"""
    view = facts.get("_view")
    if not view:
        view = WV.weld_topology_view(V, VT, F, FT, vertex_digits=4, uv_digits=4)
    VTw = np.asarray(VT, float); Fw = view["Fw"]; FTw = view["FT_orig"]
    groups = view["groups"]
    stacks = [s for s in relations.get("stacks", []) if s.get("kind") in ("intentional_mirror_stack", "intentional_duplicate_stack")]
    if not stacks:
        return dict(groups=[], n_groups=0, max_instances=0, max_stack_depth=0)
    from core.mesh_topo import lazy_union_find
    find, union, _c = lazy_union_find()
    involved = set()
    for s in stacks:
        a, b = int(s["chart_a"]), int(s["chart_b"])
        involved.add(a); involved.add(b); union(a, b)
    buckets = collections.defaultdict(list)
    for c in involved:
        buckets[find(c)].append(c)
    try:
        import cv2
    except ImportError:
        cv2 = None
        from PIL import Image, ImageDraw
    out = []
    for gi, (root, charts) in enumerate(sorted(buckets.items(), key=lambda kv: -len(kv[1]))):
        if len(charts) < 2:
            continue
        charts = sorted(charts)
        kinds = collections.Counter()
        shared_area = 0.0; max_depth = 1; shared_frac = 0.0
        for s in stacks:
            if int(s["chart_a"]) in charts and int(s["chart_b"]) in charts:
                kinds[s["kind"]] += 1; shared_area += float(s.get("overlap_area") or 0.0)
        if len(Fw):
            # One mask per chart: repeated polygons in a chart count once.
            depth = np.zeros((grid, grid), np.uint32)
            for c in charts:
                if cv2 is not None:
                    canvas = np.zeros((grid, grid), np.uint8)
                else:
                    image = Image.new("L", (grid, grid))
                    draw = ImageDraw.Draw(image)
                for fi in groups[c]:
                    ft = [int(t) for t in FTw[int(fi)]]
                    if len(ft) < 3:
                        continue
                    pts = VTw[ft]
                    if not np.isfinite(pts).all():
                        continue
                    poly = np.round(pts * grid).astype(np.int32)
                    if cv2 is not None:
                        cv2.fillPoly(canvas, [poly], 1)
                    else:
                        draw.polygon([tuple(point) for point in poly.tolist()], fill=1)
                depth += canvas if cv2 is not None else np.asarray(image)
            covered = int((depth >= 1).sum()); shared = int((depth >= 2).sum())
            max_depth = int(depth.max()) if depth.size else 1
            shared_frac = float(shared) / max(covered, 1)
            # 解析面积仍来自已验证的 overlap_area，不由栅格估计。
        out.append(dict(group_id=gi, charts=charts, instances=len(charts), max_stack_depth=max_depth,
                        shared_uv_area=round(shared_area, 8),
                        shared_frac_of_group_uv=round(shared_frac, 4),
                        relation_counts=dict(kinds)))
    return dict(groups=out, n_groups=len(out),
                max_instances=max((g["instances"] for g in out), default=0),
                max_stack_depth=max((g["max_stack_depth"] for g in out), default=0))


def evaluate_uv_policy(facts, relations, policy="bake_projection", *, res=None, **overrides):
    """第三层：按下游用途输出 PASS / WARN / FAIL、缺陷动作与风险区域。"""
    if policy not in POLICIES:
        raise ValueError("unknown policy %r (choose from %s)" % (policy, ", ".join(POLICIES)))
    cfg = dict(POLICIES[policy]); cfg.update(overrides)
    res = int(res or facts["res"]); px = float(res) * float(res)
    defects = []
    self_px = facts["self_overlap_area"] * px
    # Presence is a measured fact; the policy's tolerance remains in cfg.
    has_self_overlap = self_px > 0
    out_of_canvas_count = facts["out_of_canvas_faces"]
    has_out_of_canvas_faces = out_of_canvas_count > 0

    def add(kind, severity, count, action, detail, charts=None):
        if count and count > 0:
            defects.append(dict(kind=kind, severity=severity, count=int(count),
                                action=action, detail=detail, charts=charts or []))

    add("nonfinite_uv", "FAIL", facts["nonfinite_uv_vertices"] + facts["nonfinite_vertices"],
        "reject_or_clean", "NaN/Inf 顶点或 UV 坐标", [])
    add("invalid_faces", "FAIL", facts["invalid_faces"], "reject_or_clean",
        "缺角点/越界索引/非有限 UV 的面", [])
    add("zero_area", "FAIL", facts["zero_area"], "local_repair", "零面积 UV 三角面（硬失败）")
    add("flip_faces", "FAIL", facts["flip_faces"], "local_repair",
        "局部非预期翻面（整岛负向已单列，不混计）")

    neg = facts["whole_negative_charts"]
    if neg:
        sev = "INFO" if cfg["allow_whole_negative_chart"] else ("WARN" if policy == "uv_space_generation" else "FAIL")
        act = "canonicalize" if sev != "FAIL" else "canonicalize_or_reject"
        add("whole_negative_chart", sev, neg, act,
            "整岛 UV 镜像：%d 个 chart；策略=%s" % (neg, "允许/回正" if sev != "FAIL" else "不允许"),
            [d["chart"] for d in relations.get("whole_negative_charts", [])])

    # 同 chart 内部（自交/局部重叠）
    self_pairs = max(0, int(facts["overlap_pairs"]) - int(facts["cross_chart_pairs"]))
    if self_px > cfg["self_overlap_px_budget"]:
        add("self_overlap", "FAIL", self_pairs or 1, "local_repair",
            "同 chart 自交面积 %.2f px（预算 %.1f px @%d）" % (self_px, cfg["self_overlap_px_budget"], res))
    elif has_self_overlap:
        add("self_overlap", "WARN", self_pairs or 1, "record_risk",
            "微小同 chart 自交 %.2f px（≤预算 %.1f px），记录风险区域" % (self_px, cfg["self_overlap_px_budget"]))

    # 跨 chart 关系：有意堆叠 vs 未知冲突
    for s in relations.get("stacks", []):
        kind = s["kind"]; pair_px = s["overlap_px"]
        if kind == "intentional_mirror_stack":
            if cfg["allow_mirror_stack"] and not cfg["require_unique_texels"]:
                add("intentional_mirror_stack", "INFO", 1, "allowed",
                    "已验证镜像堆叠 chart %d↔%d，%.2f px" % (s["chart_a"], s["chart_b"], pair_px), [s["chart_a"], s["chart_b"]])
            else:
                add("intentional_mirror_stack", "FAIL", 1, "unique_space_required_or_split",
                    "镜像堆叠 chart %d↔%d 占用共享纹素，UV 空间生成要求独占" % (s["chart_a"], s["chart_b"]),
                    [s["chart_a"], s["chart_b"]])
        elif kind == "intentional_duplicate_stack":
            if cfg["allow_duplicate_stack"] and not cfg["require_unique_texels"]:
                add("intentional_duplicate_stack", "INFO", 1, "allowed",
                    "已验证重复部件堆叠 chart %d↔%d，%.2f px" % (s["chart_a"], s["chart_b"], pair_px), [s["chart_a"], s["chart_b"]])
            else:
                add("intentional_duplicate_stack", "FAIL", 1, "unique_space_required_or_split",
                    "重复部件堆叠 chart %d↔%d 占用共享纹素" % (s["chart_a"], s["chart_b"]), [s["chart_a"], s["chart_b"]])
        else:
            if pair_px <= cfg["unknown_overlap_px_per_pair"] and pair_px <= cfg["unknown_overlap_px_total"]:
                add("unknown_overlap", "WARN", 1, "record_conflict",
                    "未知跨岛重叠 chart %d↔%d，%.2f px ≤ 容差，保留 unknown 状态" % (s["chart_a"], s["chart_b"], pair_px),
                    [s["chart_a"], s["chart_b"]])
            else:
                add("unknown_overlap", "FAIL", 1, "resolve_conflict",
                    "未知跨岛重叠 chart %d↔%d，%.2f px 超过容差，标记冲突" % (s["chart_a"], s["chart_b"], pair_px),
                    [s["chart_a"], s["chart_b"]])
    if has_out_of_canvas_faces:
        ok_udim = bool(cfg["udim_allowed"])
        sev = "WARN" if ok_udim or not cfg["strict_out_of_canvas"] else "FAIL"
        add("out_of_canvas", sev, out_of_canvas_count,
            "allowed_udim" if ok_udim else "clamp_or_repack",
            "UV 越出 [0,1] 的面数=%d，uv_min=%s uv_max=%s" % (
                out_of_canvas_count, facts["uv_min"], facts["uv_max"]))
    if facts["audit_legal"] is False and not defects:
        add("audit_legal_false", "FAIL", 1, "inspect", "whole_atlas_audit.audit_legal=False（未归入已知类别）")

    sevs = [d["severity"] for d in defects]
    verdict = "FAIL" if "FAIL" in sevs else ("WARN" if "WARN" in sevs else "PASS")
    return dict(
        policy=policy, res=res, verdict=verdict,
        counts={s: sevs.count(s) for s in ("FAIL", "WARN", "INFO")},
        defects=defects,
        risk_regions=[dict(kind=d["kind"], charts=d["charts"], detail=d["detail"])
                      for d in defects if d["severity"] in ("WARN", "FAIL")],
        config={k: cfg[k] for k in sorted(cfg)},
    )


_EVALUATE_UV_DEFAULTS = {
    "policy": "bake_projection", "res": 2048, "area_tol": 1e-12,
    "zero_tol": 1e-12, "material_of_face": None, "tol_frac": 0.02,
}
normalize_evaluate_uv_params = _uv_params.make_param_normalizer(
    _EVALUATE_UV_DEFAULTS, "evaluate_uv")


def evaluate_uv(V, VT, F, FT, params=None, **overrides):
    """一站式入口，返回 JSON 友好 dict（不含内部大数组）。

    本入口配置（policy/res/area_tol/zero_tol/material_of_face/tol_frac）通过 params
    映射或关键字覆盖；其余关键字继续透传给 evaluate_uv_policy 作为策略覆盖项。
    """
    cfg_over = {k: overrides.pop(k) for k in list(overrides) if k in _EVALUATE_UV_DEFAULTS}
    cfg = normalize_evaluate_uv_params(params, **cfg_over)
    policy = cfg["policy"]; res = cfg["res"]
    facts = measure_uv_facts(V, VT, F, FT, res=res, area_tol=cfg["area_tol"],
                             zero_tol=cfg["zero_tol"])
    rel = classify_uv_relations(facts, material_of_face=cfg["material_of_face"],
                                tol_frac=cfg["tol_frac"])
    rep = evaluate_uv_policy(facts, rel, policy=policy, res=res, **overrides)
    return dict(verdict=rep["verdict"], policy=policy, res=int(res),
                facts=_public(facts), relations=rel, policy_report=rep)


def main(argv=None):
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="UV 事实→关系→用途判词（PASS/WARN/FAIL）")
    ap.add_argument("obj")
    ap.add_argument("--policy", default="bake_projection", choices=sorted(POLICIES))
    ap.add_argument("--res", type=int, default=2048)
    ap.add_argument("--area-tol", type=float, default=1e-12)
    ap.add_argument("--zero-tol", type=float, default=1e-12)
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    from core.cli import require_input_file
    if not require_input_file(a.obj, "输入 OBJ"):
        return 2
    from core import uv_semantic_core as core
    V, VT, F, FT = core.load_obj(a.obj)
    out = evaluate_uv(V, VT, F, FT, policy=a.policy, res=a.res,
                      area_tol=a.area_tol, zero_tol=a.zero_tol)
    if a.json:
        write_json(a.json, out)
    f = out["facts"]; p = out["policy_report"]
    print("UVPOL %s policy=%s verdict=%s charts=%d flips=%d neg_charts=%d overlap_px=%.1f stacks=%s" % (
        _os.path.basename(a.obj), a.policy, p["verdict"], f["charts"], f["flip_faces"],
        f["whole_negative_charts"], f["overlap_px"], out["relations"]["counts"]))
    for d in p["defects"]:
        print("  [%s] %s x%d → %s | %s" % (d["severity"], d["kind"], d["count"], d["action"], d["detail"]))
    return 0 if p["verdict"] == "PASS" else (2 if p["verdict"] == "WARN" else 1)


if __name__ == "__main__":
    raise SystemExit(main())
