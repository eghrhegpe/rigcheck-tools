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
import json
import math

SCHEMA = "skirt_proxy_coverage/1"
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


def evaluate(truth, spec, proxies=None):
    """主评估。返回覆盖率文档；不做阈值判定（两条裙摆阈值仍 null）。"""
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
        "precision": None,
        "precision_why": ("没有独立负样本候选集：真实穿透点集合只含真穿透位置，"
                          "无法定义 FP。代理体积/表面点数不是 Precision"),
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
    a = ap.parse_args(argv)
    truth = json.loads(open(a.truth, encoding="utf-8").read())
    spec = json.loads(open(a.spec, encoding="utf-8").read())
    doc = evaluate(truth, spec, a.proxies.split(",") if a.proxies else None)
    open(a.out, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    flat = {}
    for r, row in doc["recall_by_region"].items():
        for pid, v in row.items():
            flat["%s/%s" % (r, pid)] = None if v is None else round(v, 3)
    print("COVERAGE %s points=%d recall=%s precision=None" % (a.out, doc["truth"]["points"], flat))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())