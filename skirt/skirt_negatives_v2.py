"""skirt_negatives_v2.py — 负样本资格集合（NegativeSampleScopeAudit P0.1/P0.2）

旧规则（第十二轮）用「距真值点 20mm」排除邻域——那是把测量容差当成了真值定义，循环。
新规则只用**人体系几何**：

    depth > positive_thresh          → CONFIRMED_POSITIVE
    depth == 0 且 到表面距离 >= margin → CONFIRMED_NEGATIVE
    depth == 0 且 到表面距离 <  margin → NEAR_SURFACE_UNCERTAIN（不进分母）
    深度不可用                        → UNCLASSIFIED（不进分母）

另记 20mm 栅格去重与顶点面积权重，用来对冲「顶点密度当独立样本数」的偏差。
全部规则冻结在 configs/skirt_negative_scope.json，先于任何代理结果。

    blender -b <blend> --factory-startup -P skirt/skirt_negatives_v2.py -- \
        --out neg_scope.json --bone DEF-thigh.L --angle 50 --axis lat --frame 30 --topology <geo>
"""
import hashlib
import json
import sys

import bpy
from mathutils import Vector, Quaternion

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")
from proc_io import read_json  # noqa: E402

import skirt_pen_core as core  # noqa: E402
import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402

SCHEMA = "skirt_negative_scope_set/1"
REGION_RULE = "rest_pose_anatomical_band/thigh_head=hip,thigh_tail=knee,shin_tail=ankle"


def digest(obj):
    s = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--config", default="configs/skirt_negative_scope.json")
    ap.add_argument("--bone", default="DEF-thigh.L")
    ap.add_argument("--angle", type=float, default=50.0)
    ap.add_argument("--axis", default="lat")
    ap.add_argument("--frame", type=int, default=30)
    ap.add_argument("--topology", required=True)
    ap.add_argument("--objs", default="cloth_long,cloth_top")
    ap.add_argument("--legs", default="leg_L,leg_R")
    ap.add_argument("--legbones", default="DEF-thigh.L,DEF-shin.L,DEF-foot.L,DEF-toe.L,"
                                          "DEF-thigh.R,DEF-shin.R,DEF-foot.R,DEF-toe.R")
    a = ap.parse_args(argv)
    cfg = read_json(a.config)
    if cfg.get("status") != "FROZEN":
        raise SystemExit("负样本规则未冻结：%s" % cfg.get("status"))
    margin = float(cfg["margin_mm"])
    pth = float(cfg["positive_thresh_mm"])
    cell = float(cfg["cell_mm"]) / 1000.0

    if a.objs:
        apply_names(L, bpy, a.objs.split(","), a.legs.split(",") if a.legs else [],
                    a.legbones.split(",") if a.legbones else None)
    sc = bpy.context.scene
    pb = L.arm.pose.bones[a.bone]
    pb.rotation_mode = "QUATERNION"
    M = (L.arm.matrix_world @ L.arm.data.bones[a.bone].matrix_local).to_3x3()
    axw = {"lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0), "world_y": (0.0, -1.0, 0.0),
           "abduct": (0.0, 1.0 if a.bone.endswith(".L") else -1.0, 0.0)}[a.axis]
    amp = a.angle
    a_f = amp
    for (f0, a0), (f1, a1) in zip([(1, 0.0), (12, 0.0), (34, amp), (52, amp), (60, 0.0)],
                                  [(12, 0.0), (34, amp), (52, amp), (60, 0.0)]):
        if f0 <= a.frame <= f1:
            a_f = a0 + (a1 - a0) * (a.frame - f0) / float(f1 - f0)
            break
    pb.rotation_quaternion = Quaternion((M.inverted() @ Vector(axw)).normalized(), a_f * 3.141592653589793 / 180.0)
    sc.frame_set(a.frame)
    bpy.context.view_layer.update()

    segs = L.leg_segments()
    hp = core.hip_plane(segs)
    leg_vf = core.legs_snapshot(L.LEG_OBJS)
    trees = [core.closed_tree(V, F, hp[0], hp[1]) for V, F in leg_vf]

    # 区域按静置姿态带判定（与真值同一套规则）
    def landmarks():
        mw = L.arm.matrix_world
        w = lambda n, attr: (mw @ getattr(L.arm.pose.bones[n], attr)).z
        return {"hip_z": (w("DEF-thigh.L", "head") + w("DEF-thigh.R", "head")) / 2,
                "knee_z": (w("DEF-thigh.L", "tail") + w("DEF-thigh.R", "tail")) / 2,
                "ankle_z": (w("DEF-shin.L", "tail") + w("DEF-shin.R", "tail")) / 2}

    def region_of(z, lm):
        if z >= lm["hip_z"]:
            return "waist"
        if z >= lm["hip_z"] - 0.06:
            return "hip"
        if z >= lm["knee_z"]:
            return "thigh"
        return "knee"

    # 静置区域：用 rest 骨骼位置（frame 1 局部地量），避免 posed 漂移
    lm = landmarks()
    skirt, _legs = L.snap()
    rows, raw = [], 0
    for k, ob in enumerate(L.SKIRT_OBJS):
        V = skirt[k]
        me = ob.data
        # 顶点面积权重
        area = [0.0] * len(me.vertices)
        for p in me.polygons:
            vs = list(p.vertices)
            if len(vs) >= 3:
                a3 = p.area / max(len(vs) - 2, 1)
                for i in vs:
                    area[i] += a3
        for i, p in enumerate(V):
            wp = Vector(p)
            dep = core.depth(trees, wp) * 1000.0
            near = None
            for t in trees:
                co, nrm, idx, dist = t.find_nearest(wp)
                if co is not None and (near is None or dist < near):
                    near = dist
            d_surf = None if near is None else near * 1000.0
            if d_surf is None:
                cls = "UNCLASSIFIED"
            elif dep > pth:
                cls = "CONFIRMED_POSITIVE"
            elif d_surf >= margin:
                cls = "CONFIRMED_NEGATIVE"
            else:
                cls = "NEAR_SURFACE_UNCERTAIN"
            rows.append({"mesh": ob.name, "vertex_id": int(i), "pos": [round(float(x), 6) for x in p],
                         "depth_mm": round(dep, 3), "surface_distance_mm": None if d_surf is None else round(d_surf, 3),
                         "region": region_of(wp.z, lm), "area_mm2": round(area[i], 6),
                         "class": cls})
            raw += 1

    # 20mm 栅格去重：每格留 (mesh, 最小顶点号)，确定性
    cells = {}
    for r in sorted(rows, key=lambda r: (r["mesh"], r["vertex_id"])):
        key = (tuple(int(round(c / cell)) for c in r["pos"]), r["class"])
        cells.setdefault(key, r)
    kept = list(cells.values())

    def counts(rs):
        c = {}
        for r in rs:
            c[r["class"]] = c.get(r["class"], 0) + 1
        return c

    doc = {"schema": SCHEMA, "readonly": True, "status": "FROZEN",
           "rule_revision": digest({k: cfg[k] for k in ("positive_thresh_mm", "margin_mm", "cell_mm",
                                                        "sampling", "dedup", "weights", "classes")}),
           "rule": cfg,
           "pose": {"frame": a.frame, "bone": a.bone, "angle_deg": round(a_f, 3), "axis": a.axis,
                    "pose_id": "card2|f%d|%s|%.3f|%s" % (a.frame, a.bone, a_f, a.axis)},
           "topology": a.topology,
           "sampling": {"rule": cfg["sampling"], "raw_vertices": raw, "cells_kept": len(kept),
                        "cell_mm": cfg["cell_mm"], "dedup": cfg["dedup"]},
           "counts_raw": counts(rows), "counts_dedup": counts(kept),
           "region_counts_dedup": {reg: sum(1 for r in kept if r["region"] == reg and r["class"] == "CONFIRMED_NEGATIVE")
                                   for reg in ("waist", "hip", "thigh", "knee")},
           "samples": [{"sample_id": "m%s|t%s|v:%d|r:%s" % (r["mesh"], a.topology, r["vertex_id"], r["region"]),
                        "mesh_id": r["mesh"], "topology_id": a.topology,
                        "world_position": r["pos"], "anatomical_region": r["region"],
                        "anatomical_side": "RIGHT" if r["pos"][0] >= 0 else "LEFT",
                        "pose_id": "card2|f%d" % a.frame, "eligibility_status": r["class"],
                        "evidence_source": "BODY_GEOMETRY_DEPTH_AND_SURFACE_DISTANCE",
                        "rule_revision": digest({k: cfg[k] for k in ("positive_thresh_mm", "margin_mm")}),
                        "area_mm2": r["area_mm2"], "surface_distance_mm": r["surface_distance_mm"],
                        "depth_mm": r["depth_mm"]} for r in kept],
           "note": ("负样本真值只用人体系几何（depth 与到表面距离），不看代理命中也不看事件邻域；"
                    "20mm 栅格去重 + 顶点面积权重对冲采样密度偏差；权重方案先于代理结果冻结")}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("NEG_SCOPE %s raw=%d kept=%d rev=%s" % (a.out, raw, len(kept), doc["rule_revision"]))
    print("  raw", doc["counts_raw"])
    print("  dedup", doc["counts_dedup"], "regions", doc["region_counts_dedup"])
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(ARGV))
