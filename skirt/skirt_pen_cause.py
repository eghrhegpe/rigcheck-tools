"""skirt_pen_cause.py — 穿透「为什么这么深」的结构探针（权重份额 / 冻结带 / 角度扫描 / 深点归属）

    blender -b --factory-startup -P skirt/skirt_pen_cause.py -- <blend> [--mode all]
            [--bone DEF-thigh.R] [--axis lat] [--angle 50]
            [--sweep 20,30,37,40,43,46,50] [--out r.json]

为什么要有（2026-12-14 第五轮）：89mm 这种极值，光看数字没法说清是「权重画坏了」还是
「裙子根本没跟着腿动」。本件把四件事拆开量，各自独立成段：

  structure  裙骨列/层几何、constraints、action；cloth_long/cloth_top 的权重份额
  frozen     大腿权重 < 0.05 的「不吃腿带」在摆动前后位移了多少（裙子有没有跟）
  sweep      单侧单轴逐角扫描 max/超阈点数（看深度是不是随角度单调）
  attrib     超阈点的权重份额、髋下高度、邻边拉伸比（看是不是权重撕裂）

口径限制：
  - 只读，不改任何阈值，不写 baselines（要落盘由调用方 --out 自己决定）；
  - 深度语义沿用 `skirt_pen_core`（腿闭合体 + 三轴奇偶投票 + 最近点距离），
    `attrib` 里的 `limb_radius_mm` 是沿大腿→小腿折线分箱的近似肢半径；
  - 邻边拉伸比 = 变形后边长 / rest 边长，1.00 表示没有拉伸（整体平移而非撕裂）。
"""
import argparse
import json
import math
import os
import sys

import bpy
from mathutils import Quaternion, Vector
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # noqa: E402
from proc_io import write_json  # noqa: E402
from paths_hash import TOOL_REPO_ROOT  # noqa: E402


def _boot(blend):
    bpy.ops.wm.open_mainfile(filepath=blend)
    here = str(TOOL_REPO_ROOT)
    sys.path.insert(0, here)
    sys.path.insert(0, os.path.join(here, "skirt"))
    import skirt_pen_fix_lib as L
    from skirt_name_override import apply as apply_names
    apply_names(
        L, bpy,
        ["cloth_long", "cloth_top"], ["leg_L", "leg_R"],
        ["DEF-thigh.L", "DEF-shin.L", "DEF-foot.L", "DEF-toe.L",
         "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R", "DEF-toe.R"],
    )
    return L


def _axes(name):
    return {"world_y": (0.0, -1.0, 0.0), "lat": (1.0, 0.0, 0.0), "up": (0.0, 0.0, 1.0)}[name]


def _reset(arm):
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)


def _pose(arm, bone, axis, deg):
    _reset(arm)
    M = (arm.matrix_world @ arm.data.bones[bone].matrix_local).to_3x3()
    ax = (M.inverted() @ Vector(_axes(axis))).normalized()
    arm.pose.bones[bone].rotation_quaternion = Quaternion(ax, math.radians(deg))
    bpy.context.view_layer.update()


def _thigh_share(ob, gi, sides=("L", "R")):
    """顶点 → 指定侧（或两侧合计）大腿权重份额。"""
    idx = {s: gi["DEF-thigh." + s] for s in sides if "DEF-thigh." + s in gi}
    out = []
    for v in ob.data.vertices:
        tot = sum(g.weight for g in v.groups) or 1e-9
        w = sum(g.weight for g in v.groups if g.group in idx.values()) / tot
        out.append(w)
    return out


def _share_pct(ob):
    tot = {}
    for v in ob.data.vertices:
        s = sum(g.weight for g in v.groups) or 1e-9
        for g in v.groups:
            nm = ob.vertex_groups[g.group].name
            tot[nm] = tot.get(nm, 0.0) + g.weight / s
    n = len(ob.data.vertices)
    buckets = {"SKIRT": 0.0, "DEF-thigh": 0.0, "DEF-shin": 0.0, "hips_spine": 0.0, "other": 0.0}
    for nm, w in tot.items():
        if nm.startswith("SKIRT"):
            buckets["SKIRT"] += w
        elif nm.startswith("DEF-thigh"):
            buckets["DEF-thigh"] += w
        elif nm.startswith("DEF-shin"):
            buckets["DEF-shin"] += w
        elif nm.startswith(("hips", "DEF-spine", "DEF-pelvis")):
            buckets["hips_spine"] += w
        else:
            buckets["other"] += w
    return {k: round(v / n * 100.0, 1) for k, v in buckets.items()}


def mode_structure(L):
    arm = L.arm
    res = {"skirt_skeleton": {}, "weights": {}}
    cols = {}
    for b in arm.data.bones:
        if b.name.startswith("SKIRT-") and b.name != "SKIRT-ROOT":
            _, i, layer = b.name.split("-")
            cols.setdefault(i, []).append((int(layer), b.head_local.copy(), b.tail_local.copy()))
    tips = {i: max(vs, key=lambda v: v[0])[2] for i, vs in cols.items()}
    angles = sorted(round(math.degrees(math.atan2(t.y, t.x)), 1) for t in tips.values())
    radii = [round(math.hypot(t.x, t.y), 3) for t in tips.values()]
    root = arm.data.bones["SKIRT-ROOT"]
    res["skirt_skeleton"] = {
        "columns": len(cols),
        "layers_per_column": sorted({len(v) for v in cols.values()}),
        "bone_count": sum(len(v) for v in cols.values()) + 1,
        "root": root.name,
        "root_parent": root.parent.name if root.parent else None,
        "rest_root_z_m": round(root.head_local.z, 3),
        "hem_z_m": round(min(t.z for t in tips.values()), 3),
        "tip_radius_m": round(sum(radii) / len(radii), 3),
        "tip_radius_spread_m": round(max(radii) - min(radii), 4),
        "tip_angles_deg": angles,
        "constraints_on_skirt_chain": sorted(
            {c.type for pb in arm.pose.bones if pb.name.startswith("SKIRT-") for c in pb.constraints}
        ),
        "has_action": bool(arm.animation_data and arm.animation_data.action),
    }
    for nm in ("cloth_long", "cloth_top"):
        ob = bpy.data.objects.get(nm)
        if not ob:
            continue
        gi = {g.name: g.index for g in ob.vertex_groups}
        entry = {"verts": len(ob.data.vertices), "groups": len(ob.vertex_groups),
                 "share_pct": _share_pct(ob),
                 "modifiers": [m.type for m in ob.modifiers],
                 "parent": ob.parent.name if ob.parent else None}
        if nm == "cloth_long":
            for s in ("L", "R"):
                w = _thigh_share(ob, gi, (s,))
                band = [v for v, x in zip(ob.data.vertices, w) if x > 0.05]
                hip = arm.matrix_world @ arm.data.bones["DEF-thigh." + s].head
                zs = [((arm.matrix_world @ v.co).z - hip.z) * 1000.0 for v in band]
                entry["per_side_thigh_" + s] = {
                    "verts_gt_0.05": len(band),
                    "share_sum_pct": round(sum(w) / len(w) * 100.0, 1),
                    "share_max": round(max(w), 3),
                    "band_z_below_hip_mm": [round(min(zs), 0), round(max(zs), 0)] if zs else None,
                }
        res["weights"][nm] = entry
    return res


def mode_frozen(L, bone, axis, angle):
    arm = L.arm
    ob = bpy.data.objects["cloth_long"]
    rest = [v.co.copy() for v in ob.data.vertices]
    gi = {g.name: g.index for g in ob.vertex_groups}
    w = _thigh_share(ob, gi)
    _pose(arm, bone, axis, angle)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    pos = [v.co.copy() for v in me.vertices]
    blind = [i for i in range(len(w)) if w[i] < 0.05]
    disp = sorted((rest[i] - pos[i]).length * 1000.0 for i in blind)
    return {"pose": {"bone": bone, "axis": axis, "angle_deg": angle},
            "blind_verts": len(blind), "total_verts": len(ob.data.vertices),
            "blind_max_disp_mm": round(disp[-1], 2),
            "blind_p95_disp_mm": round(disp[int(len(disp) * 0.95)], 2),
            "blind_median_disp_mm": round(disp[len(disp) // 2], 2)}


def mode_sweep(L, bone, axis, angles):
    arm = L.arm
    rows = []
    for ang in angles:
        _pose(arm, bone, axis, ang)
        skirt, legs = L.snap()
        ds = L.depths(skirt, legs)
        mx = max(float(d.max()) if len(d) else 0.0 for d in ds)
        n = sum(int((d > 10.0).sum()) for d in ds)
        rows.append({"deg": ang, "max_mm": round(mx, 2), "points": n})
    return {"bone": bone, "axis": axis, "sweep": rows}


def mode_attrib(L, bone, axis, angle):
    arm = L.arm
    ob = bpy.data.objects["cloth_long"]
    rest = [v.co.copy() for v in ob.data.vertices]
    gi = {g.name: g.index for g in ob.vertex_groups}
    w = _thigh_share(ob, gi)
    inc = {}
    for e in ob.data.edges:
        a, b = e.vertices
        inc.setdefault(a, []).append(b)
        inc.setdefault(b, []).append(a)
    _pose(arm, bone, axis, angle)
    skirt, legs = L.snap()
    ds = L.depths(skirt, legs)
    names = [o.name for o in L.SKIRT_OBJS]
    d = ds[names.index("cloth_long")]
    dg = bpy.context.evaluated_depsgraph_get()
    me = ob.evaluated_get(dg).to_mesh()
    pos = [v.co.copy() for v in me.vertices]
    th = arm.matrix_world @ arm.pose.bones["DEF-thigh." + bone[-1]].head
    sh = arm.matrix_world @ arm.pose.bones["DEF-shin." + bone[-1]].tail
    axis_n = (sh - th).normalized()
    lg = bpy.data.objects["leg_" + bone[-1]].evaluated_get(dg)
    radii = []
    for v in lg.to_mesh().vertices:
        q = bpy.data.objects["leg_" + bone[-1]].matrix_world @ v.co
        t = (q - th).dot(axis_n)
        if 0.0 <= t <= (sh - th).length:
            radii.append((t, ((q - th) - axis_n * t).length))
    rows = []
    for i in range(len(d)):
        if d[i] <= 10.0:
            continue
        st = [((pos[i] - pos[j]).length * 1000.0) / max((rest[i] - rest[j]).length * 1000.0, 1e-6)
              for j in inc.get(i, [])]
        p = arm.matrix_world @ me.vertices[i].co
        t = (p - th).dot(axis_n)
        near = [r for tt, r in radii if abs(tt - t) < 0.03]
        R = max(near) * 1000.0 if near else None
        rows.append({"idx": i, "depth_mm": round(float(d[i]), 1),
                     "thigh_share": round(w[i], 3),
                     "z_below_hip_mm": round((p.z - th.z) * 1000.0, 0),
                     "limb_radius_mm": round(R, 1) if R else None,
                     "depth_over_limb_radius": round(float(d[i]) / R, 2) if R else None,
                     "edge_stretch_max": round(max(st), 2) if st else None})
    rows.sort(key=lambda r: -r["depth_mm"])
    return {"model": "skirt_pen_cause/attrib", "bone": bone, "axis": axis, "angle_deg": angle,
            "points_over_10mm": len(rows), "top": rows[:10],
            "pen_thigh_share_avg": round(sum(r["thigh_share"] for r in rows) / max(len(rows), 1), 3),
            "mesh_thigh_share_avg": round(sum(w) / len(w), 3)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--mode", default="all",
                    choices=["all", "structure", "frozen", "sweep", "attrib"])
    ap.add_argument("--bone", default="DEF-thigh.R")
    ap.add_argument("--axis", default="lat", choices=["lat", "world_y", "up"])
    ap.add_argument("--angle", type=float, default=50.0)
    ap.add_argument("--sweep", default="20,30,37,40,43,46,50")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv)

    L = _boot(a.blend)
    out = {"asset": os.path.basename(a.blend)}
    if a.mode in ("all", "structure"):
        out["structure"] = mode_structure(L)
    if a.mode in ("all", "frozen"):
        _reset(L.arm)
        out["frozen"] = mode_frozen(L, a.bone, a.axis, a.angle)
    if a.mode in ("all", "sweep"):
        out["sweep"] = mode_sweep(L, a.bone, a.axis, [float(x) for x in a.sweep.split(",")])
    if a.mode in ("all", "attrib"):
        out["attrib"] = mode_attrib(L, a.bone, a.axis, a.angle)
    _reset(L.arm)
    print("CAUSE " + json.dumps(out, ensure_ascii=False))
    if a.out:
        write_json(a.out, out, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else None))