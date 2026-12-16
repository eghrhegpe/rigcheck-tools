"""skirt_truth_tags.py — 真值语义双标签（第十三轮 P0 审计口径，纯 Python 可测）

裁决原文：不能把「深埋」当剔除理由，也不能无条件把深埋点当普通表面穿透点。
所以一个点带**两个独立标签**，各自可为 True / False / None（None = 证据不足，不是 False）：

    truth_tags = {"surface_crossing": ..., "deep_interior": ...}

分类规则（显式、可审计、不依赖代理当前能不能覆盖）：

  surface_crossing = True   需要有「裙布边跨越人体表面」的几何证据（符号翻转的边 ≥1）
  surface_crossing = False  仅当该邻域网格质量合格、且确实查不到任何跨越边
  surface_crossing = None   邻域存在边界边/非流形/法线异常，查不到跨越边也不能断言「没有」

  deep_interior = True      inside_depth_mm >= DEEP_MM（声明常量，不按读数分布拟合）
  deep_interior = False     inside_depth_mm <  DEEP_MM
  deep_interior = None      深度缺失

两个标签互不排斥：一个深埋点可以同时是某次表面穿越的内部结果。
"""
import skirt_truth_protocol as PROTOCOL

DEEP_MM = PROTOCOL.deep_mm()          # 冻结协议常量，不从读数分布拟合
MIN_EDGES = PROTOCOL.min_edges()
SURFACE_QUALITY_OK = "OK"

SURFACE_CROSSING = "SURFACE_CROSSING"
DEEP_INTERIOR = "DEEP_INTERIOR"
BOTH = "SURFACE_CROSSING+DEEP_INTERIOR"
UNCLASSIFIED = "UNCLASSIFIED"


def classify(rec, deep_mm=DEEP_MM):
    """rec 需要：inside_depth_mm、crossing_edges、local_surface_quality。返回两个标签。"""
    depth = rec.get("inside_depth_mm")
    edges = rec.get("crossing_edges")
    quality = rec.get("local_surface_quality", SURFACE_QUALITY_OK)

    if edges is None:
        sc = None
    elif edges >= MIN_EDGES:
        sc = True
    elif quality != SURFACE_QUALITY_OK:
        sc = None          # 查不到 ≠ 没有：邻域本身不可信
    else:
        sc = False

    if depth is None:
        di = None
    else:
        di = float(depth) >= float(deep_mm)
    return {"surface_crossing": sc, "deep_interior": di}


def truth_class(tags):
    sc, di = tags.get("surface_crossing"), tags.get("deep_interior")
    if sc is True and di is True:
        return BOTH
    if sc is True:
        return SURFACE_CROSSING
    if di is True:
        # 深埋但表面穿越证据不足/未确认：仍不能从评估里删掉
        return DEEP_INTERIOR
    if sc is None or di is None:
        return UNCLASSIFIED
    return "NON_PENETRATING"      # 两个都 False：不在真值语义内（正常不该出现在真值集合里）


def denominators(records, deep_mm=DEEP_MM):
    """分类前后分母对照。UNCLASSIFIED 不进任何已确认类别的分母。"""
    rows = []
    for r in records:
        tags = r.get("truth_tags") or classify(r, deep_mm)
        rows.append({"sample_id": r["sample_id"], "region": r.get("region"),
                     "inside_depth_mm": r.get("inside_depth_mm"),
                     "truth_tags": tags, "truth_class": truth_class(tags)})
    surf = [r for r in rows if r["truth_tags"]["surface_crossing"] is True]
    deep = [r for r in rows if r["truth_tags"]["deep_interior"] is True]
    unc = [r for r in rows if r["truth_class"] == UNCLASSIFIED]
    return {
        "all_points": len(rows),
        "surface_crossing_denominator": len(surf),
        "deep_interior_denominator": len(deep),
        "both": len([r for r in rows if r["truth_class"] == BOTH]),
        "unclassified": len(unc),
        "surface_only": len([r for r in rows if r["truth_class"] == SURFACE_CROSSING]),
        "deep_only": len([r for r in rows if r["truth_class"] == DEEP_INTERIOR]),
        "unclassified_never_in_denominator": True,
        "rows": rows,
    }
