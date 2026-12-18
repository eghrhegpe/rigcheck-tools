"""skirt_proxy_coverage.py — ProxyCoverageEvaluator（第十一轮 P1/P2/P4）

裁决原文：代理采样器不该靠「在代理表面采到多少点」算 Recall，而应回答
**对每一个真实穿透点，当前碰撞代理几何能不能检测到它**。所以这里是确定性几何查询：

  · capsule：点到线段最近距离 − 半径 = signed，signed ≤ tol 即命中；不生成表面点；
  · mesh：本资产里没有 pelvis-glute 碰撞网格（见 spec 的 absent 段），一律记 UNQUERYABLE，
    不许拿肢体胶囊去顶替（那正是上一轮 C 图证伪的思路）。

三个集合严格分开，不许互相顶替：
  GroundTruthSet（真实穿透点） / ProxyGeometry（代理几何） / Coverage（查询结果）。
真值和代理都不在本模块里生成，本模块只读、只查、只统计。

Precision 只有在存在**独立负样本候选集**时才算；没有就返回 None，绝不拿「代理体积/表面点数」冒充。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json
import math

SCHEMA = "skirt_proxy_coverage/2"
NEG_SCHEMA = "skirt_negative_set/1"
SPEC_SCHEMA = "skirt_proxy_spec/1"
TRUTH_SCHEMA = "skirt_ground_truth/1"

HIT, MISS, UNQUERYABLE = "HIT", "MISS", "UNQUERYABLE"


def _vec(p):
    return (float(p[0]), float(p[1]), float(p[2]))


def point_segment_distance_mm(p, a, b):
    """点到线段的最近距离（mm）。零长度线段退化成点距。"""
    px, py, pz = p
    ax, ay, az = a
    bx, by, bz = b
    ux, uy, uz = bx - ax, by - ay, bz - az
    L2 = ux * ux + uy * uy + uz * uz
    if L2 < 1e-18:
        d = (px - ax, py - ay, pz - az)
        return math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) * 1000.0
    t = ((px - ax) * ux + (py - ay) * uy + (pz - az) * uz) / L2
    t = max(0.0, min(1.0, t))
    cx, cy, cz = ax + t * ux, ay + t * uy, az + t * uz
    d = (px - cx, py - cy, pz - cz)
    return math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2) * 1000.0


def capsule_query(point_m, cap):
    """返回 (cls, dist_mm, signed_mm)。signed ≤ tol 记为命中（tol 是代理自身的容差，写进 spec）。"""
    dist = point_segment_distance_mm(point_m, _vec(cap["a"]), _vec(cap["b"]))
    signed = dist - float(cap["radius_m"]) * 1000.0
    tol = float(cap.get("tol_mm", 0.0))
    cls = HIT if signed <= tol else MISS
    return cls, round(dist, 3), round(signed, 3)


def _validate_spec(spec):
    if spec.get("schema") != SPEC_SCHEMA:
        raise ValueError("BAD_SPEC_SCHEMA:%s" % spec.get("schema"))
    if not spec.get("proxies") and not spec.get("absent"):
        raise ValueError("EMPTY_PROXY_SET")
    for c in spec.get("proxies", []):
        for k in ("id", "type", "provenance"):
            if not c.get(k):
                raise ValueError("PROXY_MISSING_FIELD:%s:%s" % (c.get("id"), k))
        if c["type"] == "capsule":
            for k in ("a", "b", "radius_m"):
                if k not in c:
                    raise ValueError("CAPSULE_MISSING_FIELD:%s:%s" % (c["id"], k))
            if float(c["radius_m"]) <= 0:
                raise ValueError("CAPSULE_BAD_RADIUS:%s" % c["id"])
        elif c["type"] not in ("mesh",):
            raise ValueError("PROXY_BAD_TYPE:%s:%s" % (c["id"], c["type"]))


def _validate_truth(gt):
    if gt.get("schema") != TRUTH_SCHEMA:
        raise ValueError("BAD_TRUTH_SCHEMA:%s" % gt.get("schema"))
    topo = (gt.get("sampling") or {}).get("topology")
    for p in gt.get("points", []):
        if p.get("topology") != topo:
            raise ValueError("SAMPLE_IDENTITY_DRIFT:%s" % p.get("sample_id"))
        if p.get("sample_id", "").count("|") < 3:
            raise ValueError("BAD_SAMPLE_ID:%s" % p.get("sample_id"))


def _catch_hits(points, caps):
    """对一批点跑所有胶囊，返回 {proxy_id: {点索引}}（用于负样本上的 FP 计数）。"""
    hits = {c["id"]: set() for c in caps}
    for i, p in enumerate(points):
        for c in caps:
            cls, _d, _s = capsule_query(_vec(p), c)
            if cls == HIT:
                hits[c["id"]].add(i)
    return hits


def evaluate(truth, spec, proxies=None, negatives=None, driver_side=None):
    """主评估。返回覆盖率文档；不做阈值判定（两条裙摆阈值仍 null）。

    negatives 给定时才计算 Precision：FP = 被代理判 HIT 的负样本点。
    driver_side 给定时额外统计同侧/跨侧命中（用于审查 hip 双代理命中）。
    """
    _validate_truth(truth)
    _validate_spec(spec)
    caps = [c for c in spec.get("proxies", []) if c["type"] == "capsule"]
    if proxies:
        caps = [c for c in caps if c["id"] in proxies]
    absent = spec.get("absent", [])
    pts = [p for p in truth.get("points", []) if p.get("validity", "VALID") == "VALID"]

    matrix, per_point = {}, []
    for p in pts:
        region = p["region"]
        row = matrix.setdefault(region, {c["id"]: {HIT: 0, MISS: 0, UNQUERYABLE: 0} for c in caps})
        for aid in absent:
            row.setdefault(aid["id"], {HIT: 0, MISS: 0, UNQUERYABLE: 0})[UNQUERYABLE] += 1
        rec = {"sample_id": p["sample_id"], "region": region, "depth_mm": p["depth_mm"], "by_proxy": {}}
        for c in caps:
            cls, dist, signed = capsule_query(_vec(p["world_position"]), c)
            row[c["id"]][cls] += 1
            rec["by_proxy"][c["id"]] = {"hit": cls == HIT, "class": cls,
                                        "distance_mm": dist, "signed_mm": signed}
        for aid in absent:
            rec["by_proxy"][aid["id"]] = {"hit": None, "class": UNQUERYABLE,
                                          "why": aid.get("reason", "GEOMETRY_ABSENT")}
        per_point.append(rec)

    # ---- Precision（仅在负样本集合合法时）----
    precision = None
    precision_status = "NO_NEGATIVE_SET"
    precision_by_region = {}
    if negatives is not None:
        if negatives.get("schema") != NEG_SCHEMA:
            precision_status = "INVALID_NEGATIVE_SET"
        else:
            neg_all = [n for n in negatives.get("points", []) if n.get("validity", "VALID") == "VALID"]
            neg_by_region = {}
            for n in neg_all:
                neg_by_region.setdefault(n["region"], []).append(n["world_position"])
            precision_by_region = {}
            for region, row in matrix.items():
                npts = neg_by_region.get(region, [])
                hits = _catch_hits(npts, caps) if npts else {c["id"]: set() for c in caps}
                precision_by_region[region] = {}
                for pid, cnt in row.items():
                    tp = cnt[HIT]
                    fp = len(hits.get(pid, ()))
                    precision_by_region[region][pid] = (tp / (tp + fp)) if (tp + fp) else None
            precision_status = "COMPUTED" if neg_all else "EMPTY_NEGATIVE_SET"

    # ---- 同侧/跨侧（解剖侧身份）----
    side_stats = None
    if driver_side:
        sides = {c["id"]: c.get("anatomical_side") for c in caps}
        same = cross = both = 0
        cross_only = []
        for rec in per_point:
            hit_ids = [pid for pid, v in rec["by_proxy"].items() if v.get("hit") is True]
            hs = [pid for pid in hit_ids if sides.get(pid) == driver_side]
            cs = [pid for pid in hit_ids if sides.get(pid) not in (driver_side, None, "MIDLINE")]
            same += 1 if hs else 0
            cross += 1 if cs else 0
            both += 1 if (hs and cs) else 0
            if cs:
                cross_only.append({"sample_id": rec["sample_id"], "region": rec["region"],
                                   "same_side": hs, "cross_side": cs})
        side_stats = {"driver_side": driver_side, "points": len(per_point),
                      "hit_by_same_side": same, "hit_by_cross_side": cross,
                      "hit_by_both": both, "cross_side_examples": cross_only[:10],
                      "note": "跨侧命中既可能是几何重叠，也可能是侧别映射错误，不得直接当成覆盖能力"}

    recalls = {}
    for region, row in matrix.items():
        recalls[region] = {}
        for pid, cnt in row.items():
            denom = cnt[HIT] + cnt[MISS]
            recalls[region][pid] = (cnt[HIT] / denom) if denom else None
    return {
        "schema": SCHEMA,
        "truth": {"points": len(pts), "threshold_mm": truth.get("threshold_mm"),
                  "sampling": truth.get("sampling"), "pose": truth.get("pose"),
                  "frame": truth.get("frame")},
        "proxies": {"capsules": [c["id"] for c in caps],
                    "absent": [a["id"] for a in absent],
                    "spec_provenance": {c["id"]: c["provenance"] for c in caps}},
        "matrix": matrix,
        "recall_by_region": recalls,
        "precision": (None if precision_status in ("NO_NEGATIVE_SET", "EMPTY_NEGATIVE_SET",
                                                   "INVALID_NEGATIVE_SET") else precision_by_region),
        "precision_status": precision_status,
        "precision_by_region": precision_by_region or None,
        "precision_why": ("没有独立负样本候选集：真实穿透点集合只含真穿透位置，无法定义 FP。"
                          "代理体积/表面点数不是 Precision"
                          if precision_status == "NO_NEGATIVE_SET" else
                          "负样本集合状态：%s" % precision_status),
        "side_stats": side_stats,
        "separation_note": ("覆盖 ≠ 求解：代理能查到穿透点，不代表求解器能把它推出去；"
                            "覆盖率不替代求解效果"),
        "per_point": per_point,
    }


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", required=True)
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--proxies", default=None, help="逗号分隔的代理 id 过滤")
    ap.add_argument("--negatives", default=None, help="负样本集合 JSON（给了才算 Precision）")
    ap.add_argument("--driver-side", default=None, help="旋转驱动骨的解剖侧 LEFT/RIGHT，给了才算同侧/跨侧")
    a = ap.parse_args(argv)
    truth = read_json(a.truth)
    spec = read_json(a.spec)
    neg = read_json(a.negatives) if a.negatives else None
    doc = evaluate(truth, spec, a.proxies.split(",") if a.proxies else None,
                   negatives=neg, driver_side=a.driver_side)
    open(a.out, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    flat = {}
    for r, row in doc["recall_by_region"].items():
        for pid, v in row.items():
            flat["%s/%s" % (r, pid)] = None if v is None else round(v, 3)
    print("COVERAGE %s points=%d recall=%s precision_status=%s" % (
        a.out, doc["truth"]["points"], flat, doc["precision_status"]))
    if doc.get("side_stats"):
        st = doc["side_stats"]
        print("SIDE driver=%s same=%d cross=%d both=%d of %d" % (
            st["driver_side"], st["hit_by_same_side"], st["hit_by_cross_side"], st["hit_by_both"], st["points"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())