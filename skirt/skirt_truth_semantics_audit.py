"""skirt_truth_semantics_audit.py — 真值语义逐点审计（第十三轮 P0，只读，不重采样）

对真值集合里的点逐点取证，**不移动、不重采样、不改 depth**。

关键纪律：体内判定**不再自己实现一套**。真值 depth 的定义在 `skirt_pen_core.depth`：
腿面按髋平面切开的闭合体 + 三轴奇偶投票（≥2 轴奇数=在体内），深度取最近距离。
审计若另写一套（比如 6 轴投票、原始网格最近面法线），量到的就是另一个量——
第一版就踩了这个坑：raw 网格最近面法线判「外」，parity 2/6，与真值 depth 89.709 冲突。
所以这里直接复用 `core.closed_tree` / `core.depth`，并把「depth 恒等于最近距离」
注明为**定义性质**，不当作几何证据。

产出字段：最近表面点/法线、canonical depth、局部网格质量（边界/非流形）、
裙布边跨越人体表面的条数与最近跨越位置。标签由 `skirt_truth_tags.classify` 统一给。

    blender -b <blend> --factory-startup -P skirt/skirt_truth_semantics_audit.py -- \
        --truth gt.json --out audit.json --bone DEF-thigh.L --angle 50 --axis lat --frame 30 --region knee
"""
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
import skirt_truth_tags as T  # noqa: E402

SCHEMA = "skirt_truth_semantics/1"
QUALITY_RADIUS_MM = 25.0
NEIGHBOR_RADIUS_MM = 80.0


def world_mesh(ob, dg):
    oe = ob.evaluated_get(dg)
    me = oe.to_mesh()
    mw = oe.matrix_world
    verts = [mw @ v.co for v in me.vertices]
    edges = [tuple(e.vertices) for e in me.edges]
    oe.to_mesh_clear()
    return verts, edges


def bad_topology_vertices(ob):
    """边界边（只被 1 个面用）/ 非流形边（>2）上的顶点，用原始拓扑（形变不改拓扑）。"""
    use = {}
    for p in ob.data.polygons:
        for k in p.edge_keys:
            use[k] = use.get(k, 0) + 1
    bad = set()
    for e in ob.data.edges:
        if use.get(e.key, 0) != 2:
            bad.update(e.vertices)
    return bad


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bone", default="DEF-thigh.L")
    ap.add_argument("--angle", type=float, default=0.0)
    ap.add_argument("--axis", default="lat")
    ap.add_argument("--frame", type=int, default=30)
    ap.add_argument("--region", default="knee")
    ap.add_argument("--skirt-meshes", default="cloth_long,cloth_top")
    ap.add_argument("--objs", default="cloth_long,cloth_top")
    ap.add_argument("--legs", default="leg_L,leg_R")
    ap.add_argument("--legbones", default="DEF-thigh.L,DEF-shin.L,DEF-foot.L,DEF-toe.L,"
                                          "DEF-thigh.R,DEF-shin.R,DEF-foot.R,DEF-toe.R")
    a = ap.parse_args(argv)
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

    # 与真值完全相同的体内定义（唯一事实源）
    segs = L.leg_segments()
    hp = core.hip_plane(segs)
    leg_vf = core.legs_snapshot(L.LEG_OBJS)
    trees = [core.closed_tree(V, F, hp[0], hp[1]) for V, F in leg_vf]

    # 侧别：用静置审计表（leg_R 属解剖 RIGHT）
    side_of_leg = {"leg_R": "RIGHT", "leg_L": "LEFT"}

    truth = read_json(a.truth)
    pts = [p for p in truth["points"] if p.get("region") == a.region]
    dg = bpy.context.evaluated_depsgraph_get()

    skirt_data = []
    for sm in a.skirt_meshes.split(","):
        sv, se = world_mesh(bpy.data.objects[sm], dg)
        skirt_data.append({"mesh": sm, "verts": sv, "edges": se})

    # 裙布顶点相对腿闭合体的符号（与真值同口径：最近面法线）
    def signed_of(v):
        best = None
        for t in trees:
            co, nrm, idx, dist = t.find_nearest(v)
            if co is not None and (best is None or dist < best[0]):
                best = (dist, co, nrm)
        if best is None:
            return None
        return (v - best[1]).dot(best[2])

    signs = {}
    for sd in skirt_data:
        sd["signs"] = [signed_of(v) for v in sd["verts"]]

    audit, deltas = [], []
    for p in pts:
        wp = Vector(p["world_position"])
        dep_mm = core.depth(trees, wp) * 1000.0
        deltas.append(abs(dep_mm - float(p["depth_mm"])))
        best = None
        for t in trees:
            co, nrm, idx, dist = t.find_nearest(wp)
            if co is not None and (best is None or dist < best[0]):
                best = (dist, co, nrm, idx)
        if best is None:
            raise RuntimeError("找不到最近表面：%s" % p["sample_id"])
        _d, co, nrm, idx = best

        # 最近的人体对象（用于报告侧别与拓扑质量）
        side, side_dist = None, None
        for ob, (V, F) in zip(L.LEG_OBJS, leg_vf):
            for v in V[:1]:
                pass
            t = core.closed_tree(V, F, hp[0], hp[1])
            c2, _n2, _i2, d2 = t.find_nearest(wp)
            if c2 is not None and (side_dist is None or d2 < side_dist):
                side_dist, side = d2, side_of_leg.get(ob.name, "UNKNOWN")
        bad = bad_topology_vertices(bpy.data.objects[[o.name for o in L.LEG_OBJS][0]])
        bad_pts = []
        for ob in L.LEG_OBJS:
            o = bpy.data.objects[ob.name]
            mw = o.matrix_world
            for i in bad_topology_vertices(o):
                bad_pts.append((mw @ o.data.vertices[i].co, side_of_leg.get(o.name)))
        near_bad = [b for b, s in bad_pts if s == side and (b - co).length * 1000.0 <= QUALITY_RADIUS_MM]

        crossing, nearest_cross = 0, None
        for sd in skirt_data:
            sg = sd["signs"]
            for i0, i1 in sd["edges"]:
                if sg[i0] is None or sg[i1] is None or sg[i0] * sg[i1] >= 0:
                    continue
                mid = (sd["verts"][i0] + sd["verts"][i1]) / 2.0
                d_mm = (mid - wp).length * 1000.0
                if d_mm > NEIGHBOR_RADIUS_MM:
                    continue
                crossing += 1
                nearest_cross = d_mm if nearest_cross is None else min(nearest_cross, d_mm)

        rec = {
            "sample_id": p["sample_id"], "region": p["region"], "mesh": p.get("mesh"),
            "world_position": p["world_position"],
            "truth_depth_mm": p["depth_mm"],
            "inside_depth_mm": round(dep_mm, 3),           # canonical：core.depth
            "truth_depth_delta_mm": round(dep_mm - float(p["depth_mm"]), 3),
            "depth_equals_nearest_distance": "DEFINITIONAL",  # core.depth 的返回值本就是最近距离
            "anatomical_side": side or "UNKNOWN",
            "nearest_surface_point": [round(float(x), 6) for x in co],
            "surface_normal": [round(float(x), 6) for x in nrm],
            "distance_to_surface_mm": round(float(best[0]) * 1000.0, 3),
            "nearest_normal_signed_mm": round((wp - co).dot(nrm) * 1000.0, 3),
            "crossing_edges": crossing,
            "nearest_crossing_mm": None if nearest_cross is None else round(nearest_cross, 3),
            "bad_topology_verts_nearby": len(near_bad),
            "local_surface_quality": ("CLEAN" if not near_bad else "BOUNDARY_OR_NONMANIFOLD_NEARBY"),
        }
        rec["truth_tags"] = T.classify({
            "inside_depth_mm": rec["inside_depth_mm"],
            "crossing_edges": rec["crossing_edges"],
            "local_surface_quality": ("OK" if rec["local_surface_quality"] == "CLEAN"
                                      else rec["local_surface_quality"]),
        })
        rec["truth_class"] = T.truth_class(rec["truth_tags"])
        audit.append(rec)

    doc = {"schema": SCHEMA, "readonly": True,
           "pose": {"frame": a.frame, "bone": a.bone, "angle_deg": round(a_f, 3), "axis": a.axis,
                    "driver_curve": "KEYS=[(1,0),(12,0),(34,A),(52,A),(60,0)]"},
           "containment_source": "skirt_pen_core.depth（髋平面闭合体 + 三轴奇偶投票，与真值同源）",
           "region": a.region,
           "thresholds": {"quality_radius_mm": QUALITY_RADIUS_MM,
                          "neighbor_radius_mm": NEIGHBOR_RADIUS_MM, "deep_mm": T.DEEP_MM},
           "rule": ("surface_crossing 需邻域内裙布边跨越人体表面（符号翻转）≥1；查不到且邻域网格合格才记 False；"
                    "邻域有边界/非流形则记 None。deep_interior 按声明常量 DEEP_MM，不按读数分布拟合"),
           "depth_consistency": {"max_abs_delta_mm": round(max(deltas), 3) if deltas else None},
           "points": audit,
           "counts": {"points": len(audit),
                      "surface_crossing_true": sum(1 for r in audit if r["truth_tags"]["surface_crossing"] is True),
                      "surface_crossing_none": sum(1 for r in audit if r["truth_tags"]["surface_crossing"] is None),
                      "deep_interior_true": sum(1 for r in audit if r["truth_tags"]["deep_interior"] is True),
                      "unclassified": sum(1 for r in audit if r["truth_class"] == T.UNCLASSIFIED)}}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("TRUTH_SEMANTICS %s region=%s points=%d depth_max_delta=%.3fmm" % (
        a.out, a.region, len(audit), doc["depth_consistency"]["max_abs_delta_mm"] or 0.0))
    for r in audit:
        print("  %s side=%s depth=%.2f(truth %.2f) cross=%d nearest_cross=%s class=%s" % (
            r["sample_id"].split("|")[-2], r["anatomical_side"], r["inside_depth_mm"],
            r["truth_depth_mm"], r["crossing_edges"],
            r["nearest_crossing_mm"], r["truth_class"]))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(ARGV))
