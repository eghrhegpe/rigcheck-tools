"""skirt_event_eligibility.py — 事件资格分类（EventTruthAudit P1.2，纯 Python）

资格只看**事件位置 + 姿态关节**，不看代理命中、半径或容差——否则就是「没命中就改归类」。
规则（冻结在 configs/skirt_event_eligibility.json）：

  · 侧别：事件到哪条腿（posed thigh_head → ankle 轴线）更近；
  · 膝部带：沿该腿轴线到膝关节的轴向偏移 |t| ≤ knee_band_mm → ELIGIBLE，否则 OUT_OF_SCOPE；
  · 关节缺失 → UNCLASSIFIED（不猜）。

输出 rule_revision，便于把分母钉在某一版规则上。
"""

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import hashlib
import json
import os

CONFIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "configs", "skirt_event_eligibility.json")
ELIGIBLE, OUT_OF_SCOPE, UNCLASSIFIED = "ELIGIBLE", "OUT_OF_SCOPE", "UNCLASSIFIED"


def load(path=None):
    doc = read_json(path or CONFIG)
    if doc.get("status") != "FROZEN":
        raise ValueError("ELIGIBILITY_NOT_FROZEN:%s" % doc.get("status"))
    return doc


def rule_revision(doc=None):
    d = doc or load()
    payload = {k: d[k] for k in ("rule", "knee_band_mm", "side_rule")}
    s = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def _axis_distance(p, a, b):
    import math
    ax, ay, az = p[0] - a[0], p[1] - a[1], p[2] - a[2]
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    L2 = ux * ux + uy * uy + uz * uz
    if L2 < 1e-18:
        return math.sqrt(ax * ax + ay * ay + az * az), 0.0
    t = (ax * ux + ay * uy + az * uz) / L2
    tx = t * ux - ax
    ty = t * uy - ay
    tz = t * uz - az
    return math.sqrt(tx * tx + ty * ty + tz * tz), t


def classify_events(events_doc, doc=None):
    d = doc or load()
    band = float(d["knee_band_mm"])
    joints = events_doc.get("joints_world") or {}
    rev = rule_revision(d)
    out = []
    for e in events_doc["points"]:
        pos = e["crossing_position"]
        best = None
        for side, j in joints.items():
            radial, t_hip = _axis_distance(pos, j["thigh_head"], j["ankle"])
            # 膝关节在该轴上的参数
            _r, t_knee = _axis_distance(j["knee"], j["thigh_head"], j["ankle"])
            axial = abs(t_hip - t_knee) * (( (j["ankle"][0]-j["thigh_head"][0])**2
                                            + (j["ankle"][1]-j["thigh_head"][1])**2
                                            + (j["ankle"][2]-j["thigh_head"][2])**2) ** 0.5) * 1000.0
            if best is None or radial < best[0]:
                best = (radial, side, axial)
        if best is None:
            status, side, axial = UNCLASSIFIED, "UNKNOWN", None
        else:
            _r, side, axial = best
            status = ELIGIBLE if axial <= band else OUT_OF_SCOPE
        out.append({"event_id": e["event_id"], "anatomical_side": side,
                    "axial_offset_from_knee_mm": None if axial is None else round(axial, 3),
                    "anatomical_region": e.get("anatomical_region"),
                    "knee_proxy_scope": ("KNEE_BAND_%dMM" % int(band)),
                    "eligibility_status": status, "rule_revision": rev})
    return {"schema": "skirt_event_eligibility_result/1", "rule_revision": rev,
            "knee_band_mm": band, "rule": d["rule"],
            "counts": {s: sum(1 for r in out if r["eligibility_status"] == s)
                       for s in (ELIGIBLE, OUT_OF_SCOPE, UNCLASSIFIED)},
            "eligible_event_ids": [r["event_id"] for r in out if r["eligibility_status"] == ELIGIBLE],
            "events": out}
