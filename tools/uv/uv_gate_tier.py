# -*- coding: utf-8 -*-
"""uv_gate_tier.py — UV 四层分级闸门：测量可信 / 缺陷分类 / 分级判词分离。

为什么再加一层（既有口径的问题，见 round2/A/report.md 审计节）：
  · uv_semantic_check.semantic_audit 把原始读数、缺陷分类、PASS/WARN/FAIL 判词压在同一字典；
  · uv_verdict.judge 把「翻面计数 >0」「岛数 >200（L3 编辑友好性）」一起塞进硬 FAIL；
  · uv_injectivity.audit_faces 把「整岛镜像」与「岛内局部翻折」都计入 flipped，
    exact_legal 也把整岛镜像当非法折叠——二者渲染/烘焙后果不同，必须单列。

四层结构（本模块只做分级与归类，不改既有 uv_semantic_check / uv_verdict 默认行为）：
  L0 数据合法性（硬闸门）：VT 空 / NaN·Inf / 缺角点 -1 / 越界索引 / 角数 <3 / 顶点非有限。
  L1 映射合法性（硬闸门）：local_fold 局部翻折、degenerate 零面积、unexpected_overlap
      非预期正面积重叠；whole_island_mirror 整岛镜像与 legal_reuse 合法堆叠单列归类，
      不作为硬非法（映射本身可采样/可烘焙，纹理朝向或复用关系需下游知悉）。
  L2 生产可用性（分级 PASS/WARN/FAIL）：畸变 p95/p99、逐面 UV 面积和（旧覆盖口径）、纹素密度 p5、
      缺陷面积占比、越界画布。
  L3 编辑友好性（只读数，不设闸）：岛数、微岛率、缝长、部位完整性；200 岛保留为
      高质量目标（与旧 uv_verdict 闸门口径一致），不在本层判死。

返回契约（schema=uv_gate_tier/v1）：
  {
    "schema": "uv_gate_tier/v1",
    "raw":      {原始测量值，键见 uv_terms.API_KEYS['gate_tier']},
    "defects":  [{category, severity, face_ids, chart_ids, bbox, area, evidence}],
    "verdict":  {"overall", "tiers": {L0,L1,L2,L3}, "reasons": [中文原因]},
    "thresholds": {实际取用的阈值与来源}
  }

可选 coverage_diagnostic：画布去重格心占用估计与解析上下界，不参与判词。
上下界针对裁剪至画布内的扇形三角并集，不证明拓扑合法。
旧 raw.coverage_analytical 仍表示逐面 UV 面积之和，包含重叠层及画布外面积。

L0 失败时 verdict.not_evaluated_tiers 列明未执行的层；对应 tiers 值仅为兼容占位。

用法：
  python3 tools/uv/uv_gate_tier.py <asset.obj> [--res 2048] [--coverage-grid 512] [--coverage-bounds] [--json out.json]
  退出码：0 PASS / 1 FAIL / 2 WARN。函数入口 gate_tier(V, VT, F, FT)。
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))

import argparse  # noqa: E402
import collections  # noqa: E402
import math  # noqa: E402
from typing import NamedTuple  # noqa: E402
import numpy as np  # noqa: E402

from core import limits as LIM  # noqa: E402
from core import uv_injectivity as INJ  # noqa: E402
from tools.uv import uv_semantic_check as SC  # noqa: E402
from tools.uv import uv_params as _uv_params  # noqa: E402
from core import uv_semantic_core as CORE  # noqa: E402
from proc_io import write_json  # noqa: E402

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


def _reuse_geometry(V, tri):
    return _ReuseGeometry(abs(tri["area2"]),
                          _face_3d_area(V, tri["vid3"]) if V is not None else None,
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
    def __init__(self, mesh, cfg):
        V, VT, F, FT, groups = mesh
        params, bounded_overlap = cfg
        self.V, self.VT, self.F, self.FT = V, VT, F, FT
        self.groups = groups
        self.params = params
        self.bounded_overlap = bounded_overlap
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
                triangle_geometry[i] = _reuse_geometry(V, tris[i])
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


def _l1_checks(V, VT, F, FT, groups, params, *, bounded_overlap=False):
    """L1 映射合法性：拆为翻折/镜像与精确重叠两个阶段 helper。"""
    state = _L1ChecksState((V, VT, F, FT, groups), (params, bounded_overlap))
    return state.run()

def _l1_tier(defects):
    if any(d["severity"] == "hard" for d in defects):
        return "FAIL"
    return "WARN" if any(d["severity"] == "warn" for d in defects) else "PASS"


def _source_mapping_evidence(V, VT, F, FT):
    """独立映射读数：只跑正式 L1，不将源复用门槛当作映射判词。"""
    _, params = _thresholds()
    groups = INJ.chart_groups_from_corners(F, FT, list(range(len(F))))
    defects, raw = _l1_checks(V, VT, F, FT, groups, params, bounded_overlap=True)
    tier = _l1_tier(defects)
    # The overlap scanner may stop enumerating some pairs once saturated.
    # A witnessed failure is still valid, but incomplete evidence cannot pass.
    complete = raw["overlap_pairs"] < INJ.DEFAULT_MAX_OVERLAP_PAIRS
    if not complete and tier != "FAIL":
        tier = "UNVERIFIED"
    return dict(l1_tier=tier, categories=sorted({d["category"] for d in defects}),
                overlap_scan_complete=complete)



# ------------------------------------------------------------------ L2 生产可用性
def _face_areas(V, VT, F, FT):
    """逐面 3D 面积 / UV 面积（fan 三角求和，带符号 UV 面积另存）。"""
    a3 = np.zeros(len(F)); a2 = np.zeros(len(F)); a2signed = np.zeros(len(F))
    for fi in range(len(F)):
        f = [int(v) for v in F[fi]]; t = [int(x) for x in FT[fi]]
        for k in range(1, len(f) - 1):
            vid3 = (f[0], f[k], f[k + 1]); vt3 = (t[0], t[k], t[k + 1])
            if V is not None:
                p = [V[v] for v in vid3]
                a3[fi] += 0.5 * float(np.linalg.norm(np.cross(p[1] - p[0], p[2] - p[0])))
            q = [VT[vi] for vi in vt3]
            s2 = float((q[1][0] - q[0][0]) * (q[2][1] - q[0][1])
                       - (q[1][1] - q[0][1]) * (q[2][0] - q[0][0]))
            a2[fi] += 0.5 * abs(s2); a2signed[fi] += 0.5 * s2
    return a3, a2, a2signed


def _l2_checks(V, VT, F, FT, groups, agg, res, rules, params):
    a3, a2, _a2s = _face_areas(V, VT, F, FT)
    good = (a3 > 1e-14) & (a2 > 1e-14)
    # chart 内归一的 3D/UV 面积比（与 uv_seam_metrics.measure 同口径）；f2c 一次建表，
    # 避免逐 chart 做 list 成员判断（O(面×岛) 平方回退）
    f2c = np.full(len(F), -1, dtype=np.int64)
    for ci, faces in enumerate(groups):
        f2c[np.asarray(faces, dtype=np.int64)] = ci
    ratio = np.ones(len(F))
    for ci in np.unique(f2c[f2c >= 0]):
        m = (f2c == ci) & good
        if m.any():
            base = np.median(a3[m] / a2[m])
            if base > 0:
                ratio[m] = (a3[m] / a2[m]) / base
    ratio = np.clip(ratio, 1e-6, None)
    dist = np.maximum(ratio, 1.0 / ratio)
    w = a3 / max(a3.sum(), 1e-30)

    def _pct(x, p):
        if not good.any():
            return None
        return float(np.percentile(x[good], p))

    dist_p50, dist_p95, dist_p99 = _pct(dist, 50), _pct(dist, 95), _pct(dist, 99)
    coverage = float(a2.sum())  # 旧口径：逐面面积之和，并非画布并集
    rho = np.sqrt(a2[good] * res * res / np.maximum(a3[good], 1e-30))
    med = float(np.median(rho)) if len(rho) else 0.0
    density_p5 = float(np.percentile(rho / med, 5)) if med > 0 and len(rho) else None

    nd = SC.needle_stats(VT, F, FT, res=res)
    out_canvas = SC._out_of_canvas_faces(VT, F, FT)
    total_uv = max(a2.sum(), 1e-30)
    # 缺陷面积只计：非预期重叠 + 局部翻折面积 + 针状面面积；整岛镜像与合法复用不计入
    defect_area = (agg.get("unexpected_overlap_area", 0.0)
                    + agg.get("defect_flip_area", 0.0)
                    + nd["needle_uv_area_frac"] * total_uv)
    defect_area_frac = float(defect_area / total_uv)

    defects = []
    if out_canvas > 0:
        defects.append(_defect("out_of_canvas", [], [], None, None,
                               {"faces": int(out_canvas), "reason": "UV 角点超出 [0,1] 画布，采样不成立"}))
    if nd["needle_faces_aspect_gt_1000"] > 0:
        defects.append(_defect("needle", [], [], None,
                               nd["needle_uv_area_frac"] * total_uv,
                               {"faces_gt_1000": int(nd["needle_faces_aspect_gt_1000"]),
                                "uv_area_frac": float(nd["needle_uv_area_frac"])}))

    # 分级判词
    fail_reasons, warn_reasons = [], []
    if dist_p99 is not None and dist_p99 > rules["L2_dist_p99"]:
        fail_reasons.append("畸变 p99=%.3f > %.2f" % (dist_p99, rules["L2_dist_p99"]))
    if coverage < rules["L2_coverage_fail"]:
        fail_reasons.append("有效覆盖率 %.3f < %.2f" % (coverage, rules["L2_coverage_fail"]))
    if density_p5 is not None and density_p5 < rules["L2_density_p5_fail"]:
        fail_reasons.append("密度 p5=%.2f < %.2f" % (density_p5, rules["L2_density_p5_fail"]))
    if defect_area_frac > rules["L2_defect_area_fail"]:
        fail_reasons.append("缺陷面积占比 %.3f > %.2f" % (defect_area_frac, rules["L2_defect_area_fail"]))
    if out_canvas > 0:
        fail_reasons.append("越界画布 %d 面" % out_canvas)

    if dist_p95 is not None and dist_p95 > rules["L2_dist_p95"]:
        warn_reasons.append("畸变 p95=%.3f > %.2f" % (dist_p95, rules["L2_dist_p95"]))
    if coverage < rules["L2_coverage_warn"]:
        warn_reasons.append("有效覆盖率 %.3f < %.2f" % (coverage, rules["L2_coverage_warn"]))
    if density_p5 is not None and density_p5 < rules["L2_density_p5_warn"]:
        warn_reasons.append("密度 p5=%.2f < %.2f" % (density_p5, rules["L2_density_p5_warn"]))
    if defect_area_frac > rules["L2_defect_area_warn"]:
        warn_reasons.append("缺陷面积占比 %.3f > %.2f" % (defect_area_frac, rules["L2_defect_area_warn"]))

    tier = "FAIL" if fail_reasons else ("WARN" if warn_reasons else "PASS")
    raw = dict(dist_p50=dist_p50, dist_p95=dist_p95, dist_p99=dist_p99,
               coverage_analytical=coverage, density_p5_ratio=density_p5,
               defect_area_frac=defect_area_frac, out_of_canvas_faces=int(out_canvas),
               needle_faces_gt_1000=int(nd["needle_faces_aspect_gt_1000"]),
               needle_uv_area_frac=float(nd["needle_uv_area_frac"]),
               collapsed_faces=int(nd["collapsed_faces"]))
    reasons = fail_reasons + warn_reasons
    return defects, raw, tier, reasons


# ------------------------------------------------------------------ L3 编辑友好性
def _l3_reads(V, VT, F, FT, groups, params):
    a2 = np.zeros(len(F))
    for fi in range(len(F)):
        f = [int(v) for v in F[fi]]; t = [int(x) for x in FT[fi]]
        for k in range(1, len(f) - 1):
            q = [VT[t[0]], VT[t[k]], VT[t[k + 1]]]
            s2 = float((q[1][0] - q[0][0]) * (q[2][1] - q[0][1])
                       - (q[1][1] - q[0][1]) * (q[2][0] - q[0][0]))
            a2[fi] += 0.5 * abs(s2)
    total = max(a2.sum(), 1e-30)
    f2c = np.full(len(F), -1, dtype=np.int64)
    for ci, faces in enumerate(groups):
        f2c[np.asarray(faces, dtype=np.int64)] = ci
    chart_area = np.bincount(f2c[f2c >= 0], weights=a2[f2c >= 0], minlength=len(groups))
    micro = int((chart_area < float(params["micro_island_area_frac"]) * total).sum())
    return dict(charts=len(groups), islands=len(groups), micro_islands=micro,
                micro_island_rate=float(micro / max(len(groups), 1)),
                island_quality_target=int(params["island_quality_target"]),
                seam_len_mm=None, part_complete=None)


# ------------------------------------------------------------------ 入口
def source_gate_metrics(faces, flipped_faces, cross_chart_pairs, bad_charts):
    """把源审计原始计数换成 source_gate 需要的三个百分比读数（分母均为总面数）。

    bad_charts 是坏 chart 组数，但分母沿用总面数：flipped/cross/bad 三率同分母，
    且拆点网格（chart 组=面）与焊点网格可按同一阈值口径比较；不要误当成
    bad_charts / charts 的 chart 占比。
    """
    vals = (faces, flipped_faces, cross_chart_pairs, bad_charts)
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in vals):
        raise ValueError("source audit counts must be numeric")
    for v in vals:
        if not math.isfinite(float(v)) or v < 0:
            raise ValueError("source audit counts must be finite and non-negative")
    if float(faces) <= 0:
        raise ValueError("faces must be > 0")
    den = 100.0 / float(faces)
    return {"flipped_rate_pct": float(flipped_faces) * den,
            "cross_chart_rate_pct": float(cross_chart_pairs) * den,
            "bad_charts_rate_pct": float(bad_charts) * den}


def source_gate_from_counts(stage_group, faces, flipped_faces, cross_chart_pairs, bad_charts):
    """从 uv_semantic_check.semantic_audit 风格的原始计数直接过源 UV 三档闸门。"""
    m = source_gate_metrics(faces, flipped_faces, cross_chart_pairs, bad_charts)
    return source_gate(stage_group, m["flipped_rate_pct"], m["cross_chart_rate_pct"],
                       m["bad_charts_rate_pct"])


def source_gate_from_audit(stage_group, audit):
    """从语义审计过源闸门；额外的画布越界证据阻断单图集直接复用。"""
    keys = ("faces", "flipped_faces", "cross_chart_pairs", "bad_charts")
    missing = [k for k in keys if k not in audit]
    if missing:
        raise ValueError("source audit missing keys: %s" % ", ".join(missing))
    r = source_gate_from_counts(stage_group, audit["faces"], audit["flipped_faces"],
                                audit["cross_chart_pairs"], audit["bad_charts"])
    r["audit_summary"] = {k: int(audit[k]) for k in keys}
    if "charts" in audit:
        r["audit_summary"]["charts"] = int(audit["charts"])
    # Legacy count-only callers have no canvas evidence. On the full audit
    # path, don't approve direct reuse when the single-atlas canvas failed.
    outside = audit.get("out_of_canvas_faces", 0)
    if (isinstance(outside, (bool, np.bool_)) or not isinstance(outside, (int, np.integer))
            or outside < 0):
        raise ValueError("out_of_canvas_faces must be a non-negative integer")
    if outside:
        r["audit_summary"]["out_of_canvas_faces"] = int(outside)
        r["states"]["source_out_of_canvas"] = "FAIL"
        r["reasons"].append("source_out_of_canvas=FAIL")
        r["verdict"] = "BLOCK"
    return r


def source_gate_mesh(V, VT, F, FT, stage_group, res=2048, *, mapping_evidence=False,
                     **audit_kw):
    """源 UV 审计；可另跑 L1 映射证据，不改变源判词或迁移动作。"""
    V, VT, F, FT = _normalize_gate_inputs(V, VT, F, FT)
    l0_defects, raw = _l0_checks(V, VT, F, FT)
    if not l0_defects and (V is None or raw["faces"] == 0):
        reason = "源 UV 审计需要 3D 顶点" if V is None else "源 UV 审计需要至少一个面"
        l0_defects.append(_defect("invalid_face", [], [], None, None, {"reason": reason}))
    if l0_defects:
        r = dict(verdict="BLOCK", states={"source_input_l0": "FAIL"}, metrics={},
                 reasons=["source_input_l0=FAIL"] + [d["evidence"]["reason"] for d in l0_defects],
                 audit={"status": "NOT_RUN"}, audit_summary={"faces": raw["faces"]},
                 input_defects=l0_defects)
        if mapping_evidence:
            r["mapping_evidence"] = {"l1_tier": "NOT_RUN", "categories": []}
        return r

    audit = SC.semantic_audit(V, VT, F, FT, res=res, **audit_kw)
    r = source_gate_from_audit(stage_group, audit)
    r["audit"] = {k: audit.get(k) for k in (
        "semantic_verdict", "audit_legal", "legal_stable", "faces", "bad_charts",
        "cross_chart_pairs", "flipped_faces")}
    r["audit"]["chart_count"] = int(audit.get("charts", 0))
    if mapping_evidence:
        r["mapping_evidence"] = _source_mapping_evidence(V, VT, F, FT)
    return r


def source_gate_obj(path, stage_group, res=2048, **audit_kw):
    """读取 OBJ 后跑 semantic_audit + 源 UV 三档闸门。"""
    V, VT, F, FT = CORE.load_obj(path)
    r = source_gate_mesh(V, VT, F, FT, stage_group, res=res, **audit_kw)
    r["source"] = str(path)
    return r


def source_gate(stage_group, flipped_rate_pct, cross_chart_rate_pct,
                bad_charts_rate_pct):
    """源 UV 三档闸门：DIRECT 可直接贴图复用 / REPAIR 修复或谨慎 / BLOCK 阻断。

    读 criteria/uv_source_gate.json；规则 max 口径下 limit=PASS 上界、
    warn_limit=WARN 上界（超过 warn_limit 为 FAIL）。三个 rate 均为「计数 / 总面数 × 100」，
    未知原始计数时可用 source_gate_from_counts 直接换算。
    """
    if isinstance(stage_group, str):
        stage_group = stage_group.strip()
    raw_flag = 1.0 if stage_group == "原始/混元生成源" else 0.0
    vals = {"source_raw_stage_block": raw_flag,
            "source_flip_rate": float(flipped_rate_pct),
            "source_cross_chart_rate": float(cross_chart_rate_pct),
            "source_bad_charts_rate": float(bad_charts_rate_pct)}
    states = {rid: LIM.state("uv_source_gate", rid, v) for rid, v in vals.items()}
    blocking_ids = ("source_raw_stage_block", "source_flip_rate", "source_cross_chart_rate")
    if any(states[rid] == "FAIL" for rid in blocking_ids):
        verdict = "BLOCK"
    elif any(st == "WARN" for st in states.values()) or states["source_bad_charts_rate"] == "FAIL":
        verdict = "REPAIR"
    else:
        verdict = "DIRECT"
    reasons = ["%s=%s" % (rid, st) for rid, st in states.items() if st != "PASS"]
    return dict(verdict=verdict, states=states, reasons=reasons,
                metrics=dict(raw_stage_flag=raw_flag, flipped_rate_pct=float(flipped_rate_pct),
                             cross_chart_rate_pct=float(cross_chart_rate_pct),
                             bad_charts_rate_pct=float(bad_charts_rate_pct)))


def _validated_coverage_grid(value):
    if (isinstance(value, (bool, np.bool_)) or not isinstance(value, (int, np.integer))
            or not 1 <= value <= MAX_COVERAGE_GRID):
        raise ValueError("coverage_grid must be an integer in [1, %d]" % MAX_COVERAGE_GRID)
    return int(value)


def _coverage_bounds_evidence(VT, F, FT, rules, grid):
    from tools.uv.uv_raster_coverage import analytic_coverage_bounds, certified_cell_lower
    lower, upper, reason = analytic_coverage_bounds(VT, F, FT)
    cell_lower = None
    if reason is None and grid is not None and not (grid & (grid - 1)):
        cell_lower = certified_cell_lower(VT, F, FT, grid)
        if cell_lower > upper:
            lower, upper, reason = 0., 1., "inconsistent_bounds"
        else:
            lower = max(lower, cell_lower)
    fail, warn = rules["L2_coverage_fail"], rules["L2_coverage_warn"]
    if reason:
        tier = "UNVERIFIED"
    elif upper < fail:
        tier = "FAIL"
    elif lower >= warn:
        tier = "PASS"
    elif lower >= fail and upper < warn:
        tier = "WARN"
    else:
        tier, reason = "UNVERIFIED", "interval_crosses_threshold"
    result = dict(lower=lower, upper=upper, coverage_only_tier=tier, reason=reason)
    if cell_lower is not None:
        result["certified_cell_lower"] = cell_lower
    return result


_GATE_TIER_DEFAULTS = {
    "res": 2048, "whitelist_reuse": None, "coverage_grid": None,
    "coverage_bounds": False,
}
_GATE_TIER_LEGACY_KEYS = ("res", "whitelist_reuse", "coverage_grid", "coverage_bounds")
normalize_gate_tier_params = _uv_params.make_param_normalizer(
    _GATE_TIER_DEFAULTS, "gate_tier")


def gate_tier(V, VT, F, FT, *legacy, **options):
    """四层闸门主入口。输入 0-based 数组（与 uv_semantic_core.load_obj 同形）。

    whitelist_reuse: 可选 set[(face_a, face_b)]，显式登记为复用的面对（证据最强，
    优先级高于形状候选）。
    coverage_grid: 可选格栅边长（1–2048，不等于贴图边长 res）；只补充测量证据，
    分辨率不足时可能漏掉细岛。不修改阈值、判词或退出状态。
    coverage_bounds: 可单独开启解析区间；同时给出 2 的幂次 grid 时加算可证明的
    全格下界（不把格心占用当下界）。不能证明区间同档则为 UNVERIFIED。
    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    cfg = _uv_params.bind_legacy_options(
        normalize_gate_tier_params, _GATE_TIER_LEGACY_KEYS, legacy, options, "gate_tier")
    res = cfg["res"]
    coverage_grid = cfg["coverage_grid"]
    coverage_bounds = cfg["coverage_bounds"]
    if coverage_grid is not None:
        coverage_grid = _validated_coverage_grid(coverage_grid)
    rules, params = _thresholds()
    V, VT, F, FT = _normalize_gate_inputs(V, VT, F, FT)

    l0_defects, l0_raw = _l0_checks(V, VT, F, FT)
    defects = list(l0_defects)
    tiers = {"L0": "FAIL" if any(d["severity"] == "hard" for d in l0_defects) else "PASS",
             "L1": "PASS", "L2": "PASS", "L3": "READONLY"}
    reasons = {"L0": [], "L1": [], "L2": [], "L3": []}
    raw = dict(l0_raw)

    l1_raw = {}
    if tiers["L0"] == "PASS":
        groups = INJ.chart_groups_from_corners(F, FT, list(range(len(F))))
        l1_defects, l1_raw = _l1_checks(V, VT, F, FT, groups, params)
        defects.extend(l1_defects)
        tiers["L1"] = _l1_tier(l1_defects)
        for d in l1_defects:
            reasons["L1"].append("[%s] %s" % (d["category"], d["evidence"].get("reason", "")))
        l1_raw["charts"] = len(groups)
        raw.update(l1_raw)

        l2_defects, l2_raw, l2_tier, l2_reasons = _l2_checks(
            V, VT, F, FT, groups, l1_raw, res, rules, params)
        defects.extend(l2_defects)
        tiers["L2"] = l2_tier
        reasons["L2"] = l2_reasons
        raw.update(l2_raw)

        l3_raw = _l3_reads(V, VT, F, FT, groups, params)
        raw.update(l3_raw)
    else:
        reasons["L0"] = [d["evidence"].get("reason", d["category"]) for d in l0_defects]
        groups = []

    # 总档：L0/L1/L2 任一 FAIL → FAIL；否则任一 WARN → WARN；否则 PASS。L3 不阻断。
    blocking = tiers["L0"] == "FAIL" or tiers["L1"] == "FAIL" or tiers["L2"] == "FAIL"
    warn = (tiers["L1"] == "WARN" or tiers["L2"] == "WARN"
            or any(d["severity"] == "warn" for d in defects))
    overall = "FAIL" if blocking else ("WARN" if warn else "PASS")

    verdict = {"overall": overall, "tiers": tiers,
               "reasons": reasons["L0"] + reasons["L1"] + reasons["L2"]}
    if tiers["L0"] == "FAIL":
        verdict["not_evaluated_tiers"] = ["L1", "L2", "L3"]
    result = {
        "schema": SCHEMA,
        "raw": raw,
        "defects": defects,
        "verdict": verdict,
        "thresholds": {"rules": rules, "params": params, "provisional": True},
    }
    if tiers["L0"] == "PASS" and (coverage_grid is not None or coverage_bounds):
        diag = {"clipped_to_unit_square": True}
        if coverage_grid is not None:
            from tools.uv.uv_raster_coverage import unique_coverage
            diag.update(unique_raster=unique_coverage(VT, F, FT, coverage_grid),
                        grid=coverage_grid, sampling="cell_center")
        if coverage_bounds:
            diag["analytic_bounds"] = _coverage_bounds_evidence(VT, F, FT, rules, coverage_grid)
        result["coverage_diagnostic"] = diag
    return result


def gate_tier_obj(path, res=2048, **kw):
    V, VT, F, FT = CORE.load_obj(path)
    return gate_tier(V, VT, F, FT, res=res, **kw)


def has_category(result, category):
    return any(d["category"] == category for d in result["defects"])


def category(result, category):
    for d in result["defects"]:
        if d["category"] == category:
            return d
    return None


def _parse_args(argv=None):
    ap = argparse.ArgumentParser(description="UV 四层分级闸门（L0 数据 / L1 映射 / L2 可用性 / L3 编辑友好）")
    ap.add_argument("obj")
    ap.add_argument("--res", type=int, default=2048, help="图集边长（只影响密度/px 读数）")
    ap.add_argument("--coverage-grid", type=int, metavar="N",
                    help="附加 N×N 格心占用估计（1–%d，不参与判词）" % MAX_COVERAGE_GRID)
    ap.add_argument("--coverage-bounds", action="store_true",
                    help="附加裁剪后扇形三角并集的保守区间；与 2 的幂次格栅同开可收紧下界")
    ap.add_argument("--json", default=None, help="写完整结果 JSON")
    ap.add_argument("--source-gate", metavar="STAGE_GROUP", default=None,
                    help="改跑源 UV 三档闸门（例如 贴图生成 / 原始/混元生成源）")
    ap.add_argument("--mapping-evidence", action="store_true",
                    help="源门禁模式另报 L1 映射证据，不改变源判词或退出码")
    a = ap.parse_args(argv)
    if a.mapping_evidence and a.source_gate is None:
        ap.error("--mapping-evidence requires --source-gate")
    if a.source_gate is not None:
        if not a.source_gate.strip():
            ap.error("--source-gate requires a nonblank stage group")
        if a.coverage_grid is not None or a.coverage_bounds:
            ap.error("coverage diagnostics require the tier gate, not --source-gate")
    if a.coverage_grid is not None:
        try:
            _validated_coverage_grid(a.coverage_grid)
        except ValueError as exc:
            ap.error(str(exc))
    return a


def _run_source_gate(a):
    r = source_gate_obj(a.obj, a.source_gate, res=a.res,
                        mapping_evidence=a.mapping_evidence)
    v = r["verdict"]
    print("UVSOURCE %-32s %-6s %s" % (
        _os.path.basename(a.obj), v, " ".join(r["reasons"]) or "-"))
    if a.mapping_evidence:
        evidence = r["mapping_evidence"]
        print("UVMAPPING L1=%s categories=%s%s" % (
            evidence["l1_tier"], ",".join(evidence["categories"]) or "-",
            " overlap_scan=INCOMPLETE" if evidence.get("overlap_scan_complete") is False else ""))
    if a.json:
        write_json(a.json, r, ensure_ascii=False, indent=1)
        print("UVSOURCE json=%s" % a.json)
    return {"DIRECT": 0, "BLOCK": 1, "REPAIR": 2}[v]


def _print_coverage_diagnostics(diag):
    if "unique_raster" in diag:
        print("  画布占用估计 %.2f%%（%d×%d 格心；不参与判词）" % (
            100 * diag["unique_raster"], diag["grid"], diag["grid"]))
    if "analytic_bounds" in diag:
        bounds = diag["analytic_bounds"]
        print("  画布占用区间 [%r, %r]：%s（仅覆盖率，0–1）" % (
            bounds["lower"], bounds["upper"], bounds["coverage_only_tier"]))
        if bounds["reason"] == "triangle_budget_exceeded":
            print("    超出三角形预算，未做解析裁剪")


def _run_tier_gate(a):
    r = gate_tier_obj(a.obj, res=a.res, coverage_grid=a.coverage_grid,
                      coverage_bounds=a.coverage_bounds)
    v = r["verdict"]
    shown = v["tiers"] | dict.fromkeys(v.get("not_evaluated_tiers", ()), "NOT_RUN")
    print("UVGATE %-34s %-4s L0=%s L1=%s L2=%s L3=%s" % (
        _os.path.basename(a.obj), v["overall"], shown["L0"], shown["L1"],
        shown["L2"], shown["L3"]))
    for s in v["reasons"]:
        print("  - " + s)
    _print_coverage_diagnostics(r.get("coverage_diagnostic", {}))
    if a.json:
        write_json(a.json, r, ensure_ascii=False, indent=1)
        print("UVGATE json=%s" % a.json)
    return {"PASS": 0, "FAIL": 1, "WARN": 2}[v["overall"]]


def main(argv=None):
    a = _parse_args(argv)
    from core.cli import require_input_file
    if not require_input_file(a.obj, "输入 OBJ"):
        return 2
    if a.source_gate is not None:
        return _run_source_gate(a)
    return _run_tier_gate(a)


if __name__ == "__main__":
    raise SystemExit(main())
