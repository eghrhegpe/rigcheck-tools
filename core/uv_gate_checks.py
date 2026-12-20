# -*- coding: utf-8 -*-
"""core/uv_gate_checks.py — UV 分级闸门的 L0 数据合法性与 L1 映射合法性纯检查。

集中阈值缺陷构造、输入合法性、翻折/重复/重叠/复用证据；不包含 L2/L3 读数、
入口编排或 CLI，供 `tools/uv/uv_gate_tier.py` 复用。
"""
from __future__ import annotations

import collections
from typing import NamedTuple
import numpy as np

from core import limits as LIM
from core import uv_injectivity as INJ


SCHEMA = "uv_gate_tier/v1"
MAX_COVERAGE_GRID = 2048

# 缺陷类别登记（与 defects[].category 一一对应；severity: hard=阻断 / warn=提示 / info=读数）
CATEGORIES = {
    # L0
    "zero_uv": "hard", "nonfinite_uv": "hard", "nonfinite_vertex": "hard",
    "missing_corner": "hard", "illegal_index": "hard", "invalid_face": "hard",
    # L1
    "local_fold": "hard", "degenerate": "hard", "unexpected_overlap": "hard",
    "whole_island_mirror": "warn", "legal_reuse": "warn",
    # L2
    "out_of_canvas": "hard", "needle": "warn", "dormant_overlap": "warn",
}


# ------------------------------------------------------------------ 阈值读取
def _thresholds():
    """从 criteria/uv_gate_tier.json 取阈值；返回 (rules 读数dict, params dict)。"""
    rules = {rid: LIM.limit("uv_gate_tier", rid) for rid in (
        "L2_dist_p95", "L2_dist_p99", "L2_coverage_fail", "L2_coverage_warn",
        "L2_density_p5_fail", "L2_density_p5_warn",
        "L2_defect_area_fail", "L2_defect_area_warn")}
    params = {k: LIM.param("uv_gate_tier", k) for k in (
        "reuse_area_tol", "reuse_centroid_tol", "micro_island_area_frac",
        "island_quality_target", "zero_tol", "area_tol")}
    return rules, params


def _defect(category, face_ids, chart_ids, bbox, area, evidence):
    return {
        "category": category,
        "severity": CATEGORIES[category],
        "face_ids": sorted(int(x) for x in face_ids),
        "chart_ids": sorted(int(x) for x in chart_ids),
        "bbox": bbox,
        "area": (None if area is None else float(area)),
        "evidence": evidence or {},
    }


def _uv_bbox(VT, face_ids, F, FT):
    if not face_ids:
        return None
    us, vs = [], []
    for fi in face_ids:
        for ti in FT[fi]:
            if ti is not None and int(ti) >= 0:
                us.append(VT[int(ti)][0]); vs.append(VT[int(ti)][1])
    if not us:
        return None
    return [float(min(us)), float(min(vs)), float(max(us)), float(max(vs))]


# ------------------------------------------------------------------ L0 数据合法性
def _coords(values, width):
    if values is None:
        return None
    try:
        arr = np.asarray(values, float)
    except (TypeError, ValueError, OverflowError):
        return np.empty((0, 0), float)
    return arr.reshape(0, width) if arr.shape == (0,) else arr


def _normalize_gate_inputs(V, VT, F, FT):
    V, VT = _coords(V, 3), _coords(VT, 2)
    F = np.asarray(F, dtype=object) if F is not None else np.empty((0,), dtype=object)
    FT = np.asarray(FT, dtype=object) if FT is not None else np.empty((0,), dtype=object)
    return V, VT, F, FT



def _l0_checks(V, VT, F, FT):
    defects = []
    n_faces = len(F) if F.ndim else 0
    raw = {"faces": n_faces, "zero_uv": VT is None or VT.shape == (0, 2)}

    def invalid_shape(reason):
        defects.append(_defect("invalid_face", [], [], None, None, {"reason": reason}))

    if F.ndim not in (1, 2):
        invalid_shape("F 必须是逐面角点索引列表")
    if raw["zero_uv"]:
        defects.append(_defect("zero_uv", list(range(n_faces)), [], None, 1.0,
                               {"reason": "VT 为空：该件没有 UV（零 UV 白模），无法采样"}))
        return defects, raw
    if VT.ndim != 2 or VT.shape[1] != 2:
        invalid_shape("VT 必须是 N×2 数值坐标")
    if V is not None and (V.ndim != 2 or V.shape[1] != 3):
        invalid_shape("V 必须是 N×3 数值坐标，或省略")
    if FT.ndim not in (1, 2) or len(FT) != n_faces:
        invalid_shape("F 和 FT 的面数必须一致")
    if defects:
        return defects, raw

    if not np.isfinite(VT).all():
        bad = np.unique(np.where(~np.isfinite(VT))[0])
        defects.append(_defect("nonfinite_uv", [], [], None, None,
                               {"vt_ids": [int(x) for x in bad],
                                "reason": "UV 坐标含 NaN/Inf"}))
    if V is not None and not np.isfinite(V).all():
        defects.append(_defect("nonfinite_vertex", [], [], None, None,
                               {"reason": "3D 顶点含 NaN/Inf"}))

    missing, illegal, invalid = [], [], []
    index_types = (int, np.integer)
    for fi, (f, ft) in enumerate(zip(F, FT)):
        if (not isinstance(f, (list, tuple, np.ndarray))
                or not isinstance(ft, (list, tuple, np.ndarray))
                or (isinstance(f, np.ndarray) and not f.ndim)
                or (isinstance(ft, np.ndarray) and not ft.ndim)
                or len(f) < 3 or len(f) != len(ft)):
            invalid.append(fi)
            continue
        if any(not isinstance(x, index_types) or isinstance(x, bool)
               or x < 0 or (V is not None and x >= len(V)) for x in f):
            illegal.append(fi)
            continue
        if any(x is not None and (not isinstance(x, index_types) or isinstance(x, bool)
                                  or x < -1 or x >= len(VT)) for x in ft):
            illegal.append(fi)
        if any(x is None or (isinstance(x, index_types) and x == -1) for x in ft):
            missing.append(fi)
    if missing:
        defects.append(_defect("missing_corner", missing, [], None, None,
                               {"reason": "面角点 UV 索引缺失（-1/空），无法取 UV 坐标"}))
    if illegal:
        defects.append(_defect("illegal_index", illegal, [], None, None,
                               {"reason": "V/VT 角点索引越界或不是整数"}))
    if invalid:
        defects.append(_defect("invalid_face", invalid, [], None, None,
                               {"reason": "F/FT 面角数不相等、少于 3 或无角点行"}))
    return defects, raw


# ------------------------------------------------------------------ L1 映射合法性
def _face_3d_area(V, vid3):
    p = [V[int(v)] for v in vid3]
    return 0.5 * float(np.linalg.norm(np.cross(p[1] - p[0], p[2] - p[0])))


class _ReuseGeometry(NamedTuple):
    uv_area2: float
    geo_area: float | None
    centroid: np.ndarray


def _reuse_geometry(V, tri, area_fn=_face_3d_area):
    return _ReuseGeometry(abs(tri["area2"]),
                          area_fn(V, tri["vid3"]) if V is not None else None,
                          tri["pts"].mean(axis=0))


def _pair_reuse_evidence(ta, tb, overlap_area, tol_area, tol_centroid):
    """判断跨 chart 重叠对是否为「全等叠放」复用候选。

    可复核规则（不只凭形状相似白名单）：
      · 两三角 UV 面积比在 tol_area 内；
      · 两三角 3D 面积比在 tol_area 内；
      · UV 质心距离 ≤ tol_centroid；
      · 实际交面积分别覆盖两三角至少 1 - tol_area。
    只作为几何复用候选，不能推定资产的贴图复用意图。
    """
    a2_a, a2_b = ta.uv_area2, tb.uv_area2
    uv_ratio = min(a2_a, a2_b) / max(a2_a, a2_b, 1e-30)
    # area2 是有向面积的两倍；除以较大面积得到两侧覆盖率的较小值。
    uv_overlap_coverage_min = min(1.0, overlap_area / max(0.5 * a2_a, 0.5 * a2_b, 1e-30))
    a3_a, a3_b = ta.geo_area, tb.geo_area
    a3_ratio = (min(a3_a, a3_b) / max(a3_a, a3_b, 1e-30)) if a3_a is not None else None
    centroid = float(np.linalg.norm(ta.centroid - tb.centroid))
    candidate = (uv_ratio >= 1.0 - tol_area and centroid <= tol_centroid
                 and uv_overlap_coverage_min >= 1.0 - tol_area
                 and (a3_ratio is None or a3_ratio >= 1.0 - tol_area))
    return {"reuse_candidate": bool(candidate),
            "uv_area_ratio": float(uv_ratio),
            "uv_overlap_coverage_min": float(uv_overlap_coverage_min),
            "geo_area_ratio": (None if a3_ratio is None else float(a3_ratio)),
            "centroid_dist_uv": centroid}


class _L1ChecksState:
    def __init__(self, mesh, cfg, area_fn=_face_3d_area):
        V, VT, F, FT, groups = mesh
        params, bounded_overlap = cfg
        self.V, self.VT, self.F, self.FT = V, VT, F, FT
        self.groups = groups
        self.params = params
        self.bounded_overlap = bounded_overlap
        self.area_fn = area_fn
        self.defects = []
        self.zero_tol = float(params["zero_tol"])
        self.area_tol = float(params["area_tol"])
        faces_all = list(range(len(F)))
        self.tris = INJ.triangle_faces(VT, F, FT, faces_all)
        self.tri_chart = {}
        for ci, faces in enumerate(groups):
            for fi in faces:
                self.tri_chart[fi] = ci
        # 3D 绕序一致性只算一次（全局），不再逐 chart 重复建并查集
        _par, _bad, _nonman, self.reversed_winding, _comps = INJ.face_orientation_parity(
            F, faces_all)
        self.agg = dict(
            flipped_faces=0, canonical_flipped_faces=0, mixed_sign_faces=0,
            degenerate_triangles=0, overlap_pairs=0, cross_chart_pairs=0,
            overlap_pair_area=0.0, total_signed_area=0.0, total_abs_area=0.0,
            flip_uv_area=0.0, mirror_uv_area=0.0, defect_flip_area=0.0,
            reuse_overlap_area=0.0, unexpected_overlap_area=0.0)
        self.local_fold_faces, self.mirror_faces = [], []
        self.chart_tris = collections.defaultdict(list)
        for t in self.tris:
            self.chart_tris[self.tri_chart[t["face"]]].append(t)

    def _collect_flip_defects(self):
        agg = self.agg
        zero_tol = self.zero_tol
        reversed_winding = self.reversed_winding
        tris = self.tris
        tri_chart = self.tri_chart
        for ci, _faces in enumerate(self.groups):
            ts = self.chart_tris[ci]
            face_raw = collections.defaultdict(list)
            face_can = collections.defaultdict(list)
            signed = 0.0; absarea = 0.0; deg = 0
            for t in ts:
                fi = t["face"]; s2 = t["area2"]
                face_raw[fi].append(s2)
                mul = -1.0 if fi in reversed_winding else 1.0
                face_can[fi].append(mul * s2)
                signed += 0.5 * s2; absarea += 0.5 * abs(s2)
                if abs(s2) <= zero_tol:
                    deg += 1
            agg["total_signed_area"] += signed
            agg["total_abs_area"] += absarea
            agg["degenerate_triangles"] += deg

            mixed, flip, raw_flip = [], [], []
            for fi, signs in face_can.items():
                if any(x < -zero_tol for x in signs) and any(x > zero_tol for x in signs):
                    mixed.append(fi)
                elif any(x < -zero_tol for x in signs):
                    flip.append(fi)
            for fi, signs in face_raw.items():
                if any(x < -zero_tol for x in signs):
                    raw_flip.append(fi)
            agg["flipped_faces"] += len(raw_flip)
            agg["canonical_flipped_faces"] += len(flip)
            agg["mixed_sign_faces"] += len(mixed)

            nf = len(face_can)
            canon_signed = float(sum(sum(s) for s in face_can.values())) * 0.5
            is_mirror = (not mixed and len(flip) == nf and nf > 0 and canon_signed < 0)
            raw_flip_set = set(raw_flip)
            flip_area = sum(0.5 * abs(t["area2"]) for t in ts if t["face"] in raw_flip_set)
            agg["flip_uv_area"] += flip_area
            if mixed:
                self.local_fold_faces.extend(mixed)
            if is_mirror:
                self.mirror_faces.extend(flip)
                agg["mirror_uv_area"] += flip_area
            elif flip:
                self.local_fold_faces.extend(flip)
                agg["defect_flip_area"] += flip_area

        # 退化面明细：三角面积 ≈0 所属面
        deg_set = set()
        for t in tris:
            if abs(t["area2"]) <= zero_tol:
                deg_set.add(t["face"])
        VT, F, FT = self.VT, self.F, self.FT
        if deg_set:
            self.defects.append(_defect(
                "degenerate", sorted(deg_set),
                sorted({tri_chart[f] for f in deg_set if f in tri_chart}),
                _uv_bbox(VT, sorted(deg_set), F, FT), None,
                {"degenerate_triangles": agg["degenerate_triangles"]}))
        if self.local_fold_faces:
            self.defects.append(_defect(
                "local_fold", sorted(set(self.local_fold_faces)),
                sorted({tri_chart[f] for f in self.local_fold_faces if f in tri_chart}),
                _uv_bbox(VT, sorted(set(self.local_fold_faces)), F, FT), None,
                {"reason": "岛内局部翻折：同 chart 内混合符号或局部反向（非整岛镜像）"}))
        if self.mirror_faces:
            self.defects.append(_defect(
                "whole_island_mirror", sorted(set(self.mirror_faces)),
                sorted({tri_chart[f] for f in self.mirror_faces if f in tri_chart}),
                _uv_bbox(VT, sorted(set(self.mirror_faces)), F, FT), None,
                {"reason": "整岛镜像：整 chart 同向负号、共用边一致；映射可采样/可烘焙，纹理朝向镜像，单列不归入局部翻折"}))

    def _collect_overlap_defects(self):
        V, VT, F, FT = self.V, self.VT, self.F, self.FT
        params = self.params
        agg = self.agg
        tris = self.tris
        tri_chart = self.tri_chart
        # 全图精确重叠扫描（复用 injectivity sweep-line），区分同 chart / 跨 chart 复用
        pairs, parea, _byface = INJ.find_overlaps(
            tris, area_tol=self.area_tol, max_pairs=INJ.DEFAULT_MAX_OVERLAP_PAIRS,
            hard_cap=self.bounded_overlap)
        agg["overlap_pairs"] = len(pairs)
        agg["overlap_pair_area"] = float(parea)
        reuse_pairs, unexpected_pairs = [], []
        triangle_geometry = {}

        def geometry(i):
            if i not in triangle_geometry:
                triangle_geometry[i] = _reuse_geometry(V, tris[i], self.area_fn)
            return triangle_geometry[i]

        for a, b, ar in pairs:
            ta, tb = tris[a], tris[b]
            ga, gb = tri_chart.get(ta["face"]), tri_chart.get(tb["face"])
            agg["cross_chart_pairs"] += int(ga != gb)
            ev = _pair_reuse_evidence(geometry(a), geometry(b), ar,
                                      float(params["reuse_area_tol"]),
                                      float(params["reuse_centroid_tol"]))
            ev.update({"face_a": int(ta["face"]), "face_b": int(tb["face"]),
                       "chart_a": ga, "chart_b": gb, "area": float(ar)})
            if ga != gb and ev["reuse_candidate"]:
                reuse_pairs.append(ev)
            else:
                unexpected_pairs.append(ev)

        agg["reuse_overlap_area"] = sum(x["area"] for x in reuse_pairs)
        agg["unexpected_overlap_area"] = sum(x["area"] for x in unexpected_pairs)
        if reuse_pairs:
            faces = sorted({x["face_a"] for x in reuse_pairs} | {x["face_b"] for x in reuse_pairs})
            charts = sorted({x["chart_a"] for x in reuse_pairs if x["chart_a"] is not None}
                            | {x["chart_b"] for x in reuse_pairs if x["chart_b"] is not None})
            self.defects.append(_defect(
                "legal_reuse", faces, charts,
                _uv_bbox(VT, faces, F, FT),
                sum(x["area"] for x in reuse_pairs),
                {"pair_count": len(reuse_pairs), "reuse_candidate": True,
                 "reason": "跨 chart 全等叠放（对称复用/表情卡类）；需下游确认复用关系，默认不阻断",
                 "pairs": reuse_pairs[:50]}))
        if unexpected_pairs:
            faces = sorted({x["face_a"] for x in unexpected_pairs} | {x["face_b"] for x in unexpected_pairs})
            charts = sorted({x["chart_a"] for x in unexpected_pairs if x["chart_a"] is not None}
                            | {x["chart_b"] for x in unexpected_pairs if x["chart_b"] is not None})
            self.defects.append(_defect(
                "unexpected_overlap", faces, charts,
                _uv_bbox(VT, faces, F, FT),
                sum(x["area"] for x in unexpected_pairs),
                {"pair_count": len(unexpected_pairs),
                 "reason": "非预期正面积重叠（非全等叠放），烘焙/贴图会串色",
                 "pairs": unexpected_pairs[:50]}))

    def run(self):
        self._collect_flip_defects()
        self._collect_overlap_defects()
        return self.defects, self.agg


def _l1_checks(V, VT, F, FT, groups, params, *, bounded_overlap=False,
               area_fn=_face_3d_area):
    """L1 映射合法性：拆为翻折/镜像与精确重叠两个阶段 helper。"""
    state = _L1ChecksState((V, VT, F, FT, groups), (params, bounded_overlap), area_fn)
    return state.run()

def _l1_tier(defects):
    if any(d["severity"] == "hard" for d in defects):
        return "FAIL"
    return "WARN" if any(d["severity"] == "warn" for d in defects) else "PASS"


def _source_mapping_evidence(V, VT, F, FT, *, area_fn=_face_3d_area):
    """独立映射读数：只跑正式 L1，不将源复用门槛当作映射判词。"""
    _, params = _thresholds()
    groups = INJ.chart_groups_from_corners(F, FT, list(range(len(F))))
    defects, raw = _l1_checks(V, VT, F, FT, groups, params,
                              bounded_overlap=True, area_fn=area_fn)
    tier = _l1_tier(defects)
    # The overlap scanner may stop enumerating some pairs once saturated.
    # A witnessed failure is still valid, but incomplete evidence cannot pass.
    complete = raw["overlap_pairs"] < INJ.DEFAULT_MAX_OVERLAP_PAIRS
    if not complete and tier != "FAIL":
        tier = "UNVERIFIED"
    return dict(l1_tier=tier, categories=sorted({d["category"] for d in defects}),
                overlap_scan_complete=complete)
