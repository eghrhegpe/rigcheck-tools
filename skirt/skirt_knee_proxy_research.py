"""skirt_knee_proxy_research.py — 膝部代理候选研究（第十三轮 P1.1，RESEARCH ONLY）

用户裁决：批准独立研究，不批准接入正式代理。所以本脚本只往 `--out` 写候选几何，
**不改 baselines、不改 spec、不进求解器**。候选都从当前帧的**实际腿部网格**确定性构造：

  C1  knee_mesh_capsule ：膝带顶点 PCA 主轴 → 单胶囊（轴 = PCA line，半径 = 径向 P90）
  C2  knee_mesh_chain2  ：同一批顶点按主轴中位数切两段，各自 PCA → 双胶囊链

C0（现状 thigh/shin 胶囊）不在这里生成——它是基线，由 posed spec 提供。

    blender -b <blend> --factory-startup -P skirt/skirt_knee_proxy_research.py -- \
        --out knee_candidates.json --pose-spec posed_spec.json \
        --bone DEF-thigh.L --angle 50 --axis lat --frame 30 --mesh leg_R
"""
import hashlib
import json
import sys

import bpy

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck/skirt")
from proc_io import read_json  # noqa: E402

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names  # noqa: E402

BAND_MM = 60.0
SCHEMA = "skirt_knee_candidates/1"


def digest(obj):
    s = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def radial_stats(pts, origin, axis):
    """沿给定轴的径向距离分位数。轴由关节几何给，不由 PCA 猜——膝带是垂直于肢体的薄片，
    PCA 在薄片里会挑出片内最长方向（前后/左右），不是肢体方向。"""
    rad = [((p - origin) - axis * (p - origin).dot(axis)).length for p in pts]
    rad.sort()

    def q(f):
        if not rad:
            return None
        i = min(len(rad) - 1, max(0, int(round(f * (len(rad) - 1)))))
        return round(rad[i] * 1000.0, 3)
    return {"p50": q(0.50), "p75": q(0.75), "p90": q(0.90), "p95": q(0.95)}, len(rad)


def capsule_on_axis(pts, origin, axis, t0, t1, pid, extra):
    rad, n = radial_stats(pts, origin, axis)
    a = origin + axis * t0
    b = origin + axis * t1
    return {"id": pid, "type": "capsule", "bone": extra["bone"], "segment": "knee",
            "mesh": extra["mesh"], "a": [round(float(x), 6) for x in a],
            "b": [round(float(x), 6) for x in b],
            "radius_m": round(rad["p90"] / 1000.0, 6), "tol_mm": 0.0,
            "provenance": "DERIVED_P90_RADIAL_FROM_MESH:%s:knee_band=%.0fmm:n=%d:posed_frame"
                          % (extra["mesh"], BAND_MM, n),
            "approx": True,
            "approx_note": "候选几何，仅离线研究；未接入求解器，未进 baselines",
            "anatomical_side": extra["anatomical_side"],
            "proxy_source": "INFERRED_FROM_MESH_GEOMETRY",
            "proxy_geometry_type": "CAPSULE",
            "proxy_driver_bone": extra["bone"],
            "proxy_axis_source": "JOINT_BISECTOR/posed_frame",
            "proxy_radius_method": "MESH_VERTEX_RADIAL_P90(knee_band)",
            "proxy_coordinate_frame": "blender-scene-world/+Z-up/meters",
            "radius_distribution_mm": rad, "vertex_count": n,
            "radius_slack_mm": None}


def main(argv):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--pose-spec", required=True, help="posed spec：用来锁定 pose 身份与关节位置")
    ap.add_argument("--bone", default="DEF-thigh.L")
    ap.add_argument("--angle", type=float, default=0.0)
    ap.add_argument("--axis", default="lat")
    ap.add_argument("--frame", type=int, default=30)
    ap.add_argument("--mesh", default="leg_R")
    ap.add_argument("--objs", default="cloth_long,cloth_top")
    ap.add_argument("--legs", default="leg_L,leg_R")
    ap.add_argument("--legbones", default="DEF-thigh.L,DEF-shin.L,DEF-foot.L,DEF-toe.L,"
                                          "DEF-thigh.R,DEF-shin.R,DEF-foot.R,DEF-toe.R")
    a = ap.parse_args(argv)
    if a.objs:
        apply_names(L, bpy, a.objs.split(","), a.legs.split(",") if a.legs else [],
                    a.legbones.split(",") if a.legbones else None)
    posed = read_json(a.pose_spec)
    pb = posed["pose_binding"]  # 姿态以 pose_binding 为准（角度按曲线插值，不是 --angle 字面值）
    from mathutils import Vector, Quaternion
    sc = bpy.context.scene
    pbone = L.arm.pose.bones[a.bone]
    pbone.rotation_mode = "QUATERNION"
    M = (L.arm.matrix_world @ L.arm.data.bones[a.bone].matrix_local).to_3x3()
    axw = {"lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0), "world_y": (0.0, -1.0, 0.0),
           "abduct": (0.0, 1.0 if a.bone.endswith(".L") else -1.0, 0.0)}[a.axis]
    amp = a.angle
    keys = [(1, 0.0), (12, 0.0), (34, amp), (52, amp), (60, 0.0)]
    a_f = amp
    for (f0, a0), (f1, a1) in zip(keys, keys[1:]):
        if f0 <= a.frame <= f1:
            a_f = a0 + (a1 - a0) * (a.frame - f0) / float(f1 - f0)
            break
    pbone.rotation_quaternion = Quaternion((M.inverted() @ Vector(axw)).normalized(), a_f * 3.141592653589793 / 180.0)
    sc.frame_set(a.frame)
    bpy.context.view_layer.update()

    side = next((c.get("anatomical_side") for c in posed["proxies"]
                 if c["type"] == "capsule" and c.get("mesh") == a.mesh), "UNKNOWN")
    thigh_b = "DEF-thigh.L" if a.mesh == "leg_R" else "DEF-thigh.R"
    shin_b = "DEF-shin.L" if a.mesh == "leg_R" else "DEF-shin.R"
    mw = L.arm.matrix_world
    hip = mw @ L.arm.pose.bones[thigh_b].head
    knee = mw @ L.arm.pose.bones[thigh_b].tail
    ankle = mw @ L.arm.pose.bones[shin_b].tail
    axis_leg = (ankle - hip).normalized()

    dg = bpy.context.evaluated_depsgraph_get()
    ob = bpy.data.objects[a.mesh]
    ob_eval = ob.evaluated_get(dg)
    me = ob_eval.to_mesh()
    verts = [ob_eval.matrix_world @ v.co for v in me.vertices]
    ob_eval.to_mesh_clear()
    band = [v for v in verts if abs((v - knee).dot(axis_leg)) <= BAND_MM / 1000.0]
    if len(band) < 12:
        raise RuntimeError("膝带顶点太少：%d" % len(band))

    extra = {"bone": thigh_b, "mesh": a.mesh, "anatomical_side": side}
    u = ((knee - hip).normalized() + (ankle - knee).normalized()).normalized()  # 关节角平分线
    ts = [(v - knee).dot(u) for v in band]
    t0, t1 = min(ts), max(ts)
    c1 = capsule_on_axis(band, knee, u, t0, t1, "knee_mesh_capsule_p90", extra)
    # p50 变体只作敏感性诊断：用来看「半径口径」对结果的影响，不是候选
    c1b = dict(c1)
    c1b["id"] = "knee_mesh_capsule_p50_DIAGNOSTIC"
    c1b["radius_m"] = round(c1["radius_distribution_mm"]["p50"] / 1000.0, 6)
    c1b["provenance"] = c1b["provenance"] + ":p50_diagnostic_only"
    lo = [v for v, t in zip(band, ts) if t <= 0.0]
    hi = [v for v, t in zip(band, ts) if t > 0.0]
    c2 = []
    if len(lo) >= 8 and len(hi) >= 8:
        c2 = [capsule_on_axis(lo, knee, u, t0, 0.0, "knee_mesh_chain2_a", extra),
              capsule_on_axis(hi, knee, u, 0.0, t1, "knee_mesh_chain2_b", extra)]
    # 覆盖 5 个真值点所需的「膨胀半径」参考值（只作诊断，不是候选）
    need = extra.get("need_mm")

    payload = {"knee_mesh_capsule_p90": [{"a": c1["a"], "b": c1["b"], "r": c1["radius_m"]}],
               "knee_mesh_capsule_p50_DIAGNOSTIC": [{"a": c1b["a"], "b": c1b["b"], "r": c1b["radius_m"]}],
               "knee_mesh_chain2": [{"a": c["a"], "b": c["b"], "r": c["radius_m"]} for c in c2]}
    doc = {"schema": SCHEMA, "readonly": True,
           "candidates": {"knee_mesh_capsule_p90": [c1],
                          "knee_mesh_capsule_p50_DIAGNOSTIC": [c1b],
                          "knee_mesh_chain2": c2},
           "band_mm": BAND_MM, "band_vertices": len(band),
           "joints_world": {"hip": [round(float(x), 6) for x in hip],
                            "knee": [round(float(x), 6) for x in knee],
                            "ankle": [round(float(x), 6) for x in ankle]},
           "pose_binding": pb,
           "candidate_geometry_digest": digest(payload),
           "note": "研究用候选：不改 spec、不进求解器、不写 baselines"}
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=1)
    print("KNEE_CANDIDATES %s band=%d axis=bisector" % (a.out, len(band)))
    for c in [c1, c1b] + c2:
        print("  %-22s r=%.1fmm L=%.1fmm n=%d" % (
            c["id"], c["radius_m"] * 1000, (Vector(c["b"]) - Vector(c["a"])).length * 1000,
            c["vertex_count"]))
    return 0


if __name__ == "__main__":
    ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(ARGV))
