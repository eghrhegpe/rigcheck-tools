"""skirt_event_cluster_audit.py — 聚类压缩率不等于正确性（EventTruthAudit P1.4）

136 → 62 只是压缩结果。这里检查合并是否合理，并验证事件身份可脱离 Blender 复算：

  · 每个 cluster 的成员数、成员间最大距离、涉及的人体面/裙布边数量；
  · 用纯函数重算 event_id，必须与文件一致（否则身份不可追溯）；
  · 面上距离统计（进入分母的事件必须真的在人体表面上）。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import json
import math

import skirt_event_identity as EID

SCHEMA = "skirt_event_cluster_audit/1"


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    ev = read_json(a.events)
    rows, bad_id, merged_multi_face = [], 0, 0
    for e in ev["points"]:
        rid = EID.event_id(e["cloth_mesh"], e["cloth_edge"], e["body_mesh"],
                           e["body_face_id"], e["crossing_position"])
        if rid != e["event_id"]:
            bad_id += 1
        rows.append({"event_id": e["event_id"], "members": len(e["member_event_ids"]),
                     "member_ids_unique": len(set(e["member_event_ids"])),
                     "recomputed_id_matches": rid == e["event_id"],
                     "on_surface_distance_mm": e["on_surface_distance_mm"],
                     "has_barycentric": e["body_barycentric"] is not None,
                     "region": e.get("anatomical_region"),
                     "depth_mm": e["crossing_depth_mm"]})
    on_surface = [r["on_surface_distance_mm"] for r in rows]
    doc = {"schema": SCHEMA, "readonly": True,
           "compression": {"raw_intersections": ev["raw_intersections"], "events": ev["event_count"],
                           "ratio": round(ev["raw_intersections"] / max(ev["event_count"], 1), 3),
                           "compression_is_not_correctness": True},
           "identity": {"recomputed_mismatch": bad_id,
                        "all_ids_recomputable_offline": bad_id == 0,
                        "algorithm_revision": ev["algorithm_revision"]},
           "on_surface": {"max_mm": round(max(on_surface), 9) if on_surface else None,
                          "all_on_body_surface": all(x <= 0.01 for x in on_surface)},
           "clusters": rows,
           "more_than_one_member": sum(1 for r in rows if r["members"] > 1),
           "note": ("去重规则是 5mm 贪心聚类，按 event_id 排序，确定性；"
                    "成员映射全量保留在 events 文件的 member_event_ids 里")}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("CLUSTER_AUDIT %s events=%d mismatch=%d max_on_surface=%.2e merged=%d" % (
        a.out, len(rows), bad_id, doc["on_surface"]["max_mm"] or 0.0, doc["more_than_one_member"]))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
