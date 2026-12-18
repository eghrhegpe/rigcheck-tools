"""skirt_event_truth.py — 表面穿越事件级真值（事件提取，第十三轮 P0.1，只读）

裁决原文：冻结的五个点是**深埋顶点身份**，它们不是表面穿越事件的空间锚点。
所以事件必须从真实穿越几何推出来：

  · 裙布边两端相对人体闭合体的符号相反（与真值同一套体内定义）；
  · 用**边与人体三角面的真实交点**作事件位置，不把顶点沿法线投影到表面；
  · 一条边可能穿多次，每次交点都单独成为一个事件身份；
  · 同一位置附近（EVENT_DEDUP_MM）的多个交点按确定性规则去重，代表事件保留最小 event_id。

事件身份 `event_id = digest(mesh|edge|body_face|pos)`：同一几何重复跑必须一致；
提取不读代理 spec，所以改半径不可能改事件（有测试钉住）。

    blender -b <blend> --factory-startup -P skirt/skirt_event_truth.py -- \
        --truth baselines/skirt_ground_truth_card2_flex50L_f30.json \
        --frozen baselines/skirt_truth_classification_frozen_knee_v1.json \
        --out events.json --bone DEF-thigh.L --angle 50 --axis lat --frame 30
"""
import json
import sys

import bpy
from mathutils import Vector, Quaternion
from mathutils.bvhtree import BVHTree

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")
from proc_io import read_json  # noqa: E402

import skirt_pen_core as core  # noqa: E402
import skirt_event_identity as EID  # noqa: E402
import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402

SCHEMA = "skirt_surface_event/1"
EVENT_SCOPE_MM = 120.0      # 只提取冻结深埋点附近的边（性能与关注域）
ASSOC_MM = 80.0             # 事件 ↔ 深埋点的关联半径
EVENT_DEDUP_MM = 5.0        # 同一穿越事件的去重半径
ALGORITHM = EID.ALGORITHM


def barycentric(p, a, b, c):
    v0, v1, v2 = b - a, c - a, p - a
    d00, d01, d11 = v0.dot(v0), v0.dot(v1), v1.dot(v1)
    d20, d21 = v2.dot(v0), v2.dot(v1)
    den = d00 * d11 - d01 * d01
    if abs(den) < 1e-18:
        return None
    v = (d11 * d20 - d01 * d21) / den
    w = (d00 * d21 - d01 * d20) / den
    return [round(1.0 - v - w, 6), round(v, 6), round(w, 6)]


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--truth", required=True)
    ap.add_argument("--frozen", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--bone", default="DEF-thigh.L")
    ap.add_argument("--angle", type=float, default=50.0)
    ap.add_argument("--axis", default="lat")
    ap.add_argument("--frame", type=int, default=30)
    ap.add_argument("--skirt-meshes", default="cloth_long,cloth_top")
    ap.add_argument("--scope-mm", type=float, default=EVENT_SCOPE_MM)
    ap.add_argument("--assoc-mm", type=float, default=ASSOC_MM)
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

    frozen = read_json(a.frozen)
    deep_pts = [p for p in frozen["points"]
                if p["truth_tags"]["surface_crossing"] is True or p["truth_tags"]["deep_interior"] is True]

    # 体内符号：与真值同源的闭合体
    segs = L.leg_segments()
    hp = core.hip_plane(segs)
    leg_vf = core.legs_snapshot(L.LEG_OBJS)
    sign_trees = [core.closed_tree(V, F, hp[0], hp[1]) for V, F in leg_vf]
    # 交点几何：原始人体网格（未被髋平面裁剪），面索引/重心坐标都在它上面算
    geom = []
    for ob, (V, F) in zip(L.LEG_OBJS, leg_vf):
        geom.append({"name": ob.name, "verts": [Vector(v) for v in V],
                     "faces": [list(f) for f in F],
                     "bvh": BVHTree.FromPolygons([tuple(v) for v in V], [list(f) for f in F])})

    def sign_of(p):
        best = None
        for t in sign_trees:
            co, nrm, idx, dist = t.find_nearest(p)
            if co is not None and (best is None or dist < best[0]):
                best = (dist, co, nrm)
        if best is None:
            return None
        return (p - best[1]).dot(best[2]), best[2]

    dg = bpy.context.evaluated_depsgraph_get()
    raw = []
    for sm in a.skirt_meshes.split(","):
        ob = bpy.data.objects[sm]
        oe = ob.evaluated_get(dg)
        me = oe.to_mesh()
        mw = oe.matrix_world
        verts = [mw @ v.co for v in me.vertices]
        edges = [tuple(e.vertices) for e in me.edges]
        oe.to_mesh_clear()
        for i0, i1 in edges:
            pa, pb_ = verts[i0], verts[i1]
            if all((pa - Vector(d["world_position"])).length * 1000.0 > a.scope_mm for d in deep_pts) and \
               all((pb_ - Vector(d["world_position"])).length * 1000.0 > a.scope_mm for d in deep_pts):
                continue
            sa, na = sign_of(pa)
            sb, nb = sign_of(pb_)
            if sa is None or sb is None or sa * sb >= 0:
                continue
            direction = pb_ - pa
            length = direction.length
            if length < 1e-9:
                continue
            u = direction.normalized()
            travelled, hits = 0.0, 0
            while travelled < length and hits < 8:
                best = None
                for g in geom:
                    loc, nrm, idx, dist = g["bvh"].ray_cast(pa + u * travelled, u, length - travelled)
                    if loc is not None and (best is None or dist < best[3]):
                        best = (loc, nrm, idx, dist, g)
                if best is None:
                    break
                loc, nrm, idx, dist, g = best
                face = g["faces"][idx]
                tri = [g["verts"][face[0]], g["verts"][face[1]], g["verts"][face[2]]] if len(face) >= 3 else None
                bc = barycentric(loc, tri[0], tri[1], tri[2]) if tri else None
                inside_pt = pa if sa < 0 else pb_
                co_chk, _n_chk, _i_chk, d_chk = g["bvh"].find_nearest(loc)
                dep = core.depth(sign_trees, inside_pt) * 1000.0
                payload = {"mesh": sm, "edge": [int(i0), int(i1)], "body": g["name"],
                           "face": int(idx), "pos": [round(float(x), 6) for x in loc]}
                raw.append({
                    "event_id": EID.event_id(sm, (i0, i1), g["name"], idx, loc),
                    "cloth_mesh": sm, "cloth_edge": [int(i0), int(i1)],
                    "crossing_position": payload["pos"],
                    "surface_normal": [round(float(x), 6) for x in nrm],
                    "body_mesh": g["name"], "body_face_id": int(idx),
                    "body_barycentric": bc,
                    "crossing_depth_mm": round(dep, 3),
                    "on_surface_distance_mm": round(float(d_chk) * 1000.0, 6),
                    "sign_change": {"a": round(float(sa), 8), "b": round(float(sb), 8)},
                    "inside_vertex": "a" if sa < 0 else "b",
                })
                hits += 1
                travelled += dist + 1e-5
    # 去重：按 event_id 排序后贪心聚类（确定性，无随机）
    raw.sort(key=lambda e: e["event_id"])
    clusters = []
    for e in raw:
        p = Vector(e["crossing_position"])
        for c in clusters:
            if (Vector(c["crossing_position"]) - p).length * 1000.0 <= EVENT_DEDUP_MM:
                c["member_event_ids"].append(e["event_id"])
                break
        else:
            clusters.append(dict(e, member_event_ids=[e["event_id"]]))

    for c in clusters:
        pos = Vector(c["crossing_position"])
        near = [(d, (pos - Vector(d["world_position"])).length * 1000.0) for d in deep_pts]
        near = [(d, dist) for d, dist in near if dist <= a.assoc_mm]
        near.sort(key=lambda t: t[1])
        c["source_sample_ids"] = [d["sample_id"] for d, _ in near]
        c["nearest_sample_mm"] = round(near[0][1], 3) if near else None
        if near:
            c["anatomical_region"] = near[0][0]["region"]
            c["anatomical_side"] = near[0][0]["anatomical_side"]
        else:
            c["anatomical_region"] = "UNASSOCIATED"
            c["anatomical_side"] = "UNKNOWN"

    linkage = []
    for p in deep_pts:
        wp = Vector(p["world_position"])
        cand = [( (np_len := (wp - Vector(c["crossing_position"])).length * 1000.0), c) for c in clusters]
        cand.sort(key=lambda t: t[0])
        linkage.append({"sample_id": p["sample_id"],
                        "nearest_event_id": cand[0][1]["event_id"] if cand else None,
                        "nearest_event_mm": round(cand[0][0], 3) if cand else None,
                        "events_within_80mm": sum(1 for d, _c in cand if d <= 80.0),
                        "events_within_200mm": sum(1 for d, _c in cand if d <= 200.0)})

    joints = {}
    for side, tb, sb in (("RIGHT", "DEF-thigh.L", "DEF-shin.L"), ("LEFT", "DEF-thigh.R", "DEF-shin.R")):
        if tb in L.arm.pose.bones and sb in L.arm.pose.bones:
            mwj = L.arm.matrix_world
            joints[side] = {"thigh_head": [round(float(x), 6) for x in (mwj @ L.arm.pose.bones[tb].head)],
                            "knee": [round(float(x), 6) for x in (mwj @ L.arm.pose.bones[tb].tail)],
                            "ankle": [round(float(x), 6) for x in (mwj @ L.arm.pose.bones[sb].tail)]}

    doc = {"schema": SCHEMA, "readonly": True,
           "joints_world": joints,
           "deep_sample_linkage": linkage,
           "pose": {"frame": a.frame, "bone": a.bone, "angle_deg": round(a_f, 3), "axis": a.axis},
           "algorithm_revision": EID.algorithm_revision(a.scope_mm, a.assoc_mm, EVENT_DEDUP_MM),
           "algorithm": ALGORITHM,
           "params": {"scope_mm": a.scope_mm, "association_mm": a.assoc_mm,
                      "dedup_mm": EVENT_DEDUP_MM},
           "containment_source": "skirt_pen_core.depth（与真值同源）",
           "source_deep_samples": [p["sample_id"] for p in deep_pts],
           "event_count": len(clusters),
           "raw_intersections": len(raw),
           "points": clusters,
           "note": ("事件位置来自边与人体三角面的真实交点，未把深埋顶点投影到表面；"
                    "跨多条边的同一处穿越按 dedup_mm 聚类")}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("EVENTS %s raw=%d events=%d rev=%s" % (a.out, len(raw), len(clusters), doc["algorithm_revision"]))
    for c in clusters:
        print("  %s pos=%s dep=%.1f src=%d near=%s" % (
            c["event_id"], [round(float(x), 3) for x in c["crossing_position"]],
            c["crossing_depth_mm"], len(c["source_sample_ids"]), c["nearest_sample_mm"]))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(ARGV))
