# -*- coding: utf-8 -*-
"""hand_pose.py — 手骨姿势试跑：屈曲/张开、可选连续过渡重刷权重、卫生读数与出图

    blender -b x.blend -P _rigcheck/hand_pose.py -- --curl 20,20,20 [--smooth-sigma 0.6] \
        [--save x.pose.blend] [--out dir] [--json r.json]

curl 三段分别对应 `.01/.02/.03` 的屈曲角（度，正=向掌心）；负值＝过伸（张开）。
`--smooth-sigma` 会在姿势前把指骨权重从硬分带改成沿骨链弧长的高斯过渡（0.3–0.6 可用）。
卫生读数吃 mesh_guard：边长比 p95（≤1.30 算过）、非邻接过近命中数、以及管外最大位移（串扰）。
"""
import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

try:
    import bpy
except ModuleNotFoundError:                     # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))

PALM_N = np.array([0.325, -0.463, 0.824])       # 手部 PCA 最小特征向量（掌面法线）


def parse_curl(s):
    parts = [float(x) for x in str(s or "20,20,20").split(",") if x.strip()]
    while len(parts) < 3:
        parts.append(0.0)
    return parts[:3]


def rest_co(ob):
    """静止坐标：必须读原始 mesh，不能读 evaluated（否则已经是变形后的坐标）。"""
    return np.array([ob.matrix_world @ v.co for v in ob.data.vertices], float)


def curl_bone(pb, deg, palm_n=PALM_N):
    """绕「骨向量 × 掌面法线」屈曲 deg 度（基空间轴换算）。"""
    from mathutils import Matrix, Vector
    bd = np.array(pb.bone.tail_local, float) - np.array(pb.bone.head_local, float)
    bd /= np.linalg.norm(bd) + 1e-12
    ax = np.cross(bd, np.asarray(palm_n, float))
    ax /= np.linalg.norm(ax) + 1e-12
    pb.rotation_mode = "QUATERNION"
    pb.matrix_basis = Matrix.Rotation(math.radians(deg), 4,
                                     pb.bone.matrix_local.to_3x3().inverted()
                                     @ Vector(ax.tolist()))


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    from weight import weight_cross as wc
    from mesh import mesh_guard as mg
    from pose import pose_sweep as ps

    side = str(o.get("side", "R"))
    part = str(o.get("part", ""))
    if not part:
        import finger_count as fc
        part = fc.pick_part("DEF-hand." + side, "arm_" + side)
    m = bpy.data.objects.get(part)
    if m is None:
        print("HAND_POSE SKIP 没有件 " + part)
        return 2
    arm = next((x for x in bpy.data.objects if x.type == "ARMATURE"
                and ("DEF-hand." + side) in x.data.bones), None)
    if arm is None:
        print("HAND_POSE SKIP 没有手骨")
        return 2

    gname = {m.vertex_groups[b.name].index: b.name for b in arm.data.bones
             if b.name in m.vertex_groups and wc.is_finger(b.name, side)}
    if not gname:
        print("HAND_POSE SKIP 家族内没有指骨权重")
        return 2
    V0 = rest_co(m)
    E = np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges], int)
    tube = [v.index for v in m.data.vertices
            if any(g.group in gname and g.weight > 0.3 for g in v.groups)]

    sigma = float(o.get("smooth-sigma", 0.0))
    if sigma > 0:
        res_sw = _smooth_weights(m, arm, gname, V0, sigma)
        if res_sw:
            print("HAND_POSE 重刷权重 sigma=%.2f 改 %d 顶点" % (sigma, res_sw))

    segs = parse_curl(o.get("curl"))
    clear = True
    for b in arm.pose.bones:
        b.rotation_mode = "QUATERNION"
        from mathutils import Matrix
        b.matrix_basis = Matrix.Identity(4)
    for f in [b for b in arm.pose.bones if wc.is_finger(b.name, side)]:
        seg = "." + f.name.split(".")[1]
        k = {".01": 0, ".02": 1, ".03": 2}.get(seg)
        if k is not None and abs(segs[k]) > 1e-6:
            curl_bone(f, segs[k])
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    me = m.evaluated_get(dg).to_mesh()
    P = np.array([m.matrix_world @ v.co for v in me.vertices], float)
    m.evaluated_get(dg).to_mesh_clear()

    mv = mg.moved_indices(V0, P)
    st = mg.ratio_stats(V0, P, E, mv)
    si = int(mg.near_nonadjacent(P, E, mv, tol=0.002))
    d = np.linalg.norm(P - V0, axis=1)
    out_tube = float(np.delete(d, tube).max()) if len(tube) < len(d) else 0.0
    res = {"part": part, "curl": segs, "smooth_sigma": sigma,
           "moved": len(mv), "p95": st["p95"], "max": st["max"], "self_int": si,
           "tip_p995_mm": round(float(np.percentile(d[tube], 99.5)) * 1000, 1) if tube else 0.0,
           "out_tube_mm": round(out_tube * 1000, 2)}
    ok = st["p95"] <= 1.30 and si == 0
    res["verdict"] = "PASS" if ok else "FAIL"
    print("HAND_POSE curl %s｜p95 %.2f× max %.2f× 自交 %d 管外 %.2fmm 指尖 %.1fmm｜%s" % (
        ",".join(str(x) for x in segs), st["p95"], st["max"], si, out_tube * 1000,
        res["tip_p995_mm"], res["verdict"]))

    sp = str(o.get("save", ""))
    if sp:
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(sp))
        res["saved"] = os.path.abspath(sp)
    jp = o.get("json")
    if jp:
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
        print("HAND_POSE json -> " + jp)
    return 0 if ok else 1


def _smooth_weights(m, arm, gname, V0, sigma_frac):
    """指链内权重按「到骨链折线的弧长」做高斯过渡，链内总和不变。"""
    chains = {}
    for n in gname.values():
        chains.setdefault(n.split(".")[0], []).append(n)
    changed = 0
    for pref, bones in chains.items():
        bones.sort()
        pts = [np.array(arm.data.bones[b].head_local, float) for b in bones]
        pts.append(np.array(arm.data.bones[bones[-1]].tail_local, float))
        lens = [float(np.linalg.norm(pts[i + 1] - pts[i])) for i in range(len(bones))]
        tot = sum(lens) or 1.0
        members = [v.index for v in m.data.vertices
                   if any(g.group in gname and gname[g.group].split(".")[0] == pref
                          and g.weight > 0.05 for g in v.groups)]
        for i in members:
            p = V0[i]
            acc, best_d, best_s = 0.0, None, 0.0
            for k in range(len(bones)):
                a, b = pts[k], pts[k + 1]
                t = float(np.clip(np.dot(p - a, b - a) / max(np.dot(b - a, b - a), 1e-12), 0, 1))
                q = a + t * (b - a)
                dist = float(np.linalg.norm(p - q))
                if best_d is None or dist < best_d:
                    best_d, best_s = dist, acc + t * lens[k]
                acc += lens[k]
            sig = max(sigma_frac * tot, 1e-4)
            w, acc = [], 0.0
            for k in range(len(bones)):
                w.append(math.exp(-((best_s - (acc + 0.5 * lens[k])) / sig) ** 2))
                acc += lens[k]
            s = sum(w)
            if s <= 1e-9:
                continue
            own = sum(g.weight for g in m.data.vertices[i].groups
                      if g.group in gname and gname[g.group].split(".")[0] == pref)
            for k, bn in enumerate(bones):
                m.vertex_groups[bn].add([i], w[k] / s * own, "REPLACE")
            changed += 1
    return changed


if __name__ == "__main__":
    sys.exit(main() or 0)
