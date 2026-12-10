# -*- coding: utf-8 -*-
"""skirt_constraint_probe.py — 裙摆「推离约束」是否适用：一张表关掉 ①

**背景**：§11.37 在腋下判定「推离约束作用面为零」，于是把约束改推荐给裙摆——那只是推断。
本探针把裙摆的读数一次量掉，通过就写进引擎配置，不通过就并进 known_limits L2。

**必须先分开的口径**：裙能撞的东西有两类，混在一起数就会把静态内嵌当穿模。
    LEG   腿（thigh/shin/foot）—— 抬腿才会撞
    TORSO 躯干（pelvis/spine/chest/neck）—— 裙腰围着它，静止就在里面

六档姿态（只动骨，不动权重）：
    T / LEG60 / WALK / PELVIS15  —— 交付侧四档（用户指定）
    SKIRT15 / SKIRT30            —— 负控：裙骨自己摆动（当前绑定不动它；动作层一加摆动就进这个域）

五项判词：
    P_LEG   裙面 × 腿面 相交对数（四档交付姿态应全 0）
    P_TORSO 裙面 × 躯干面 相交对数（若各姿态恒定 → 静态内嵌，不是姿态穿模）
    S       裙壳自交对数（推离不增为过）
    G       推离后裙壳到障碍面最小间隙（>1mm 判悬浮/过度）
    E       撕裂边（单面边）拉伸：比值 + 绝对 mm（短边比值会放大，两个都记）

用法：
    $RIGCHECK_BLENDER -b -P skirt_constraint_probe.py -- <rigged.glb> [--out DIR]
"""
import bpy
import sys
import json
import math
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

LEGS = ("DEF-thigh.", "DEF-shin.", "DEF-foot.", "DEF-toe.")
TORSO = ("DEF-pelvis", "DEF-spine", "DEF-chest", "DEF-neck")
SKIRT = "DEF-skirt"
PUSH_STEP = 0.001
GAP_MAX = 0.001
SELF_TOL = 0.005
TEAR_TOL = 0.05


def load(path):
    for o in list(bpy.data.objects):
        if o.type == "MESH":
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.import_scene.gltf(filepath=path)
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    ao = [x for x in bpy.context.scene.objects if x.type == "ARMATURE"][0]
    gi = {g.index: g.name for g in o.vertex_groups}
    dom = []
    for v in o.data.vertices:
        best, bw = "", -1.0
        for g in v.groups:
            if g.weight > bw:
                bw, best = g.weight, gi.get(g.group, "")
        dom.append(best)
    return o, ao, dom


def evald(o):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    w = ev.matrix_world
    vs = [w @ v.co.copy() for v in m.vertices]
    m.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in m.loop_triangles]
    ev.to_mesh_clear()
    return vs, tris


def rot_bone(ao, name, deg, axis):
    pb = ao.pose.bones.get(name)
    if not pb:
        return
    Mw = ao.matrix_world @ pb.matrix
    hw = Mw.to_translation()
    R = Matrix.Rotation(math.radians(deg), 4, Vector(axis))
    pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(hw) @ R @ Matrix.Translation(-hw) @ Mw)
    bpy.context.view_layer.update()


POSES = {
    "T": lambda ao: None,
    "LEG60": lambda ao: rot_bone(ao, "DEF-thigh.L", -60, (1, 0, 0)),
    "WALK": lambda ao: (rot_bone(ao, "DEF-thigh.L", -25, (1, 0, 0)),
                        rot_bone(ao, "DEF-thigh.R", 25, (1, 0, 0))),
    "PELVIS15": lambda ao: rot_bone(ao, "DEF-pelvis", 15, (0, 1, 0)),
    "SKIRT15": lambda ao: rot_bone(ao, "DEF-skirt", 15, (1, 0, 0)),
    "SKIRT30": lambda ao: rot_bone(ao, "DEF-skirt", 30, (1, 0, 0)),
}


def self_pairs(vs, sface):
    if not sface:
        return 0
    bvh = BVHTree.FromPolygons([tuple(v) for v in vs], sface, all_triangles=True)
    cnt, seen = 0, set()
    for a, b in bvh.overlap(bvh):
        if a >= b:
            continue
        ta, tb = sface[a], sface[b]
        if set(ta) & set(tb):
            continue
        ca = sum((vs[i] for i in ta), Vector()) / 3
        cb = sum((vs[i] for i in tb), Vector()) / 3
        if (ca - cb).length > SELF_TOL:
            continue
        if (a, b) in seen:
            continue
        seen.add((a, b))
        cnt += 1
    return cnt


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src = argv[0]
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    o, ao, dom = load(src)

    rest = [v.co.copy() for v in o.data.vertices]
    skirt_ids = [i for i in range(len(rest)) if dom[i].startswith(SKIRT)]
    me = o.data
    me.calc_loop_triangles()
    cnt_edge = {}
    for t in me.loop_triangles:
        a, b, c = t.vertices
        for e in ((a, b), (b, c), (c, a)):
            k = (min(e), max(e))
            cnt_edge[k] = cnt_edge.get(k, 0) + 1
    tear_edges = [e for e, n in cnt_edge.items() if n == 1 and all(dom[i].startswith(SKIRT) for i in e)]
    L0 = {(a, b): (rest[a] - rest[b]).length for a, b in tear_edges}
    leg_ids = [i for i in range(len(rest)) if dom[i].startswith(LEGS)]
    print("REST 裙壳 %d 点｜撕裂边 %d 条｜裙檐 z=%.3f｜腿顶 z=%.3f" % (
        len(skirt_ids), len(tear_edges),
        min(rest[i].z for i in skirt_ids), max(rest[i].z for i in leg_ids)))

    rows = []
    for tag, fn in POSES.items():
        for pb in ao.pose.bones:
            pb.matrix_basis = Matrix.Identity(4)
        bpy.context.view_layer.update()
        fn(ao)
        vs, tris = evald(o)
        sface = [t for t in tris if all(dom[i].startswith(SKIRT) for i in t)]
        lface = [t for t in tris if all(dom[i].startswith(LEGS) for i in t)]
        tface = [t for t in tris if all(dom[i].startswith(TORSO) for i in t)]
        bS = BVHTree.FromPolygons([tuple(v) for v in vs], sface, all_triangles=True)
        bL = BVHTree.FromPolygons([tuple(v) for v in vs], lface, all_triangles=True)
        bT = BVHTree.FromPolygons([tuple(v) for v in vs], tface, all_triangles=True)
        pairsL, pairsT = bS.overlap(bL), bS.overlap(bT)

        hit_verts = sorted({i for a, b in pairsL for i in sface[a]} |
                           {i for a, b in pairsT for i in sface[a]})
        pushed = [v.copy() for v in vs]
        mx = 0.0
        for i in hit_verts:
            base = vs[i].copy()
            best = None
            for bvh in (bL, bT):
                loc, nor, idx, dist = bvh.find_nearest(base)
                if loc is not None and (best is None or dist < best[2]):
                    best = (loc, nor, dist)
            if best is None:
                continue
            loc, nor, _ = best
            n = nor.normalized()
            q = base
            for step in range(1, 31):
                q = base + n * (step * PUSH_STEP)
                if (q - loc).length >= GAP_MAX:
                    break
            mx = max(mx, (q - base).length)
            pushed[i] = q

        bS2 = BVHTree.FromPolygons([tuple(v) for v in pushed], sface, all_triangles=True)
        bL2 = BVHTree.FromPolygons([tuple(v) for v in pushed], lface, all_triangles=True)
        bT2 = BVHTree.FromPolygons([tuple(v) for v in pushed], tface, all_triangles=True)
        gaps = []
        for i in hit_verts:
            g = 1e9
            for bvh in (bL, bT):
                loc, nor, idx, dist = bvh.find_nearest(pushed[i])
                if loc is not None:
                    g = min(g, dist)
            if g < 1e8:
                gaps.append(g)

        amp = amm = 0.0
        for a, b in tear_edges:
            l1 = (pushed[a] - pushed[b]).length
            amm = max(amm, abs(l1 - L0[(a, b)]))
            if L0[(a, b)] > 1e-6:
                amp = max(amp, abs(l1 / L0[(a, b)] - 1))

        rec = {"pose": tag,
               "pen_leg_before": len(pairsL), "pen_leg_after": len(bS2.overlap(bL2)),
               "pen_torso_before": len(pairsT), "pen_torso_after": len(bS2.overlap(bT2)),
               "push_verts": len(hit_verts), "push_max_mm": round(mx * 1000, 1),
               "gap_max_mm": round(max(gaps) * 1000, 2) if gaps else 0.0,
               "self_before": self_pairs(vs, sface),
               "self_after": self_pairs(pushed, sface),
               "tear_amp": round(amp, 4), "tear_abs_mm": round(amm * 1000, 2)}
        rows.append(rec)
        print("SKIRT_CONSTRAINT " + json.dumps(rec, ensure_ascii=False))

    leg_clean = all(r["pen_leg_before"] == 0 for r in rows)
    tvals = [r["pen_torso_before"] for r in rows]
    torso_static = max(tvals) - min(tvals) == 0
    push_ok = all(r["pen_leg_after"] == 0 and r["pen_torso_after"] == 0 for r in rows)
    gap_ok = all(r["gap_max_mm"] <= GAP_MAX * 1000 for r in rows)
    tear_ok = all(r["tear_amp"] <= TEAR_TOL for r in rows)
    print("VERDICT 腿全程零接触=%s｜躯干相交恒定=%s｜推离清零=%s｜间隙≤1mm=%s｜撕裂不放大=%s"
          % (leg_clean, torso_static, push_ok, gap_ok, tear_ok))
    if outdir:
        import pathlib
        pathlib.Path(outdir).mkdir(parents=True, exist_ok=True)
        p = pathlib.Path(outdir) / "skirt_constraint.json"
        p.write_text(json.dumps({"rows": rows, "checks": {
            "leg_zero": leg_clean, "torso_static": torso_static,
            "push_clear": push_ok, "gap": gap_ok, "tear": tear_ok}},
            ensure_ascii=False, indent=1))
        print("JSON", p)


if __name__ == "__main__":
    main()
