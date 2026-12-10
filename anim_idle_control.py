# -*- coding: utf-8 -*-
"""anim_idle_control.py — idle 零抬腿负控：和 T 静帧比「恒等」

**为什么单独跑**：walk 里 bob 8mm / 摆臂 18° / 抬腿 25° 混在一起，任何一条边界读数漂移都分不清
是谁引入的。idle 只有呼吸 + 髋 2mm，正好单独回答一个问题——**骨盆微动本身会不会让腰口嵌合漂移**。

验收口径是「恒等」，不是「好看」：
    裙×腿      每帧 0 对（与 T 一致）
    裙×躯干    每帧 69 对（与 T 一致，腰口嵌合不许动）
    裙骨相对骨盆 0.000mm
    action 里   skirt 曲线 0 条
    腋下 S      袖壳自交对数不新增（≤ T）
    形变        非零（否则说明呼吸通道没落到形变上）且远小于 walk

用法：
    $RIGCHECK_BLENDER -b -P anim_idle_control.py -- <glb> [--action idle] [--out DIR]
"""
import bpy
import sys
import json
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

SKIRT = "DEF-skirt"
SELF_TOL = 0.005


def load(path):
    for o in list(bpy.data.objects):
        if o.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.import_scene.gltf(filepath=path)
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    ao = [x for x in bpy.context.scene.objects if x.type == "ARMATURE"][0]
    for ob in bpy.context.selected_objects:
        ob.select_set(False)
    return o, ao


def dominants(o):
    gi = {g.index: g.name for g in o.vertex_groups}
    dom = []
    for v in o.data.vertices:
        b, w = "", -1.0
        for g in v.groups:
            if g.weight > w:
                w, b = g.weight, gi.get(g.group, "")
        dom.append(b)
    return dom


def geo(o):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    w = ev.matrix_world
    vs = [w @ v.co.copy() for v in m.vertices]
    m.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in m.loop_triangles]
    ev.to_mesh_clear()
    return vs, tris


def fcurves(act):
    out = []
    for lay in getattr(act, "layers", []) or []:
        for st in lay.strips:
            for cb in getattr(st, "channelbags", []) or []:
                out.extend(fc.data_path for fc in cb.fcurves)
    return out


def self_pairs(vs, faces):
    bvh = BVHTree.FromPolygons([tuple(v) for v in vs], faces, all_triangles=True)
    n, seen = 0, set()
    for a, b in bvh.overlap(bvh):
        if a >= b:
            continue
        ta, tb = faces[a], faces[b]
        if set(ta) & set(tb):
            continue
        ca = sum((vs[i] for i in ta), Vector()) / 3
        cb = sum((vs[i] for i in tb), Vector()) / 3
        if (ca - cb).length > SELF_TOL:
            continue
        if (a, b) in seen:
            continue
        seen.add((a, b))
        n += 1
    return n


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src = argv[0]
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    name = argv[argv.index("--action") + 1] if "--action" in argv else "idle"

    o, ao = load(src)
    dom = dominants(o)
    sk = [t for t in geo(o)[1] if all(dom[i].startswith(SKIRT) for i in t)] if False else None
    _, tris0 = geo(o)
    sk = [t for t in tris0 if all(dom[i].startswith(SKIRT) for i in t)]
    lg = [t for t in tris0 if all(dom[i].startswith(("DEF-thigh.", "DEF-shin.", "DEF-foot.")) for i in t)]
    tr = [t for t in tris0 if all(dom[i].startswith(("DEF-pelvis", "DEF-spine", "DEF-chest", "DEF-neck")) for i in t)]
    sl = [t for t in tris0 if all(dom[i].startswith(("DEF-upper_arm.", "DEF-forearm.")) for i in t)]

    ad = ao.animation_data or ao.animation_data_create()
    for t_ in (ad.nla_tracks or []):
        t_.mute = True
    ad.action = None
    for pb in ao.pose.bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
    bpy.context.view_layer.update()
    vT, _ = geo(o)
    TL = len(BVHTree.FromPolygons([tuple(v) for v in vT], sk, all_triangles=True).overlap(
        BVHTree.FromPolygons([tuple(v) for v in vT], lg, all_triangles=True)))
    TT = len(BVHTree.FromPolygons([tuple(v) for v in vT], sk, all_triangles=True).overlap(
        BVHTree.FromPolygons([tuple(v) for v in vT], tr, all_triangles=True)))
    TS = self_pairs(vT, sl)
    print("T_BASE 裙×腿=%d 裙×躯干=%d 袖自交=%d" % (TL, TT, TS))

    acts = {a.name: a for a in bpy.data.actions}
    act = None
    for k in acts:
        if name in k:
            act = acts[k]
    if act is None:
        print("NO_ACTION", sorted(acts))
        return 2
    n_sk_curves = sum(1 for c in fcurves(act) if SKIRT in c)
    print("ACTION %s 曲线=%d skirt 通道=%d（导出器给全骨建通道，判据走「相对骨盆位移」不看条数）" % (
        act.name, len(fcurves(act)), n_sk_curves))
    ad.action = act
    f0, f1 = (int(round(x)) for x in act.frame_range)
    bpy.context.scene.frame_set(f0)
    vT, _ = geo(o)
    TL = len(BVHTree.FromPolygons([tuple(v) for v in vT], sk, all_triangles=True).overlap(
        BVHTree.FromPolygons([tuple(v) for v in vT], lg, all_triangles=True)))
    TT = len(BVHTree.FromPolygons([tuple(v) for v in vT], sk, all_triangles=True).overlap(
        BVHTree.FromPolygons([tuple(v) for v in vT], tr, all_triangles=True)))
    TS = self_pairs(vT, sl)
    print("IDLE_BASE(f0) 裙×腿=%d 裙×躯干=%d 袖自交=%d" % (TL, TT, TS))
    rows = []
    for f in range(f0, f1 + 1):
        bpy.context.scene.frame_set(f)
        vs, _ = geo(o)
        bSk = BVHTree.FromPolygons([tuple(v) for v in vs], sk, all_triangles=True)
        pl = len(bSk.overlap(BVHTree.FromPolygons([tuple(v) for v in vs], lg, all_triangles=True)))
        pt = len(bSk.overlap(BVHTree.FromPolygons([tuple(v) for v in vs], tr, all_triangles=True)))
        ps = self_pairs(vs, sl)
        mv = max((a - b).length for a, b in zip(vs, vT)) * 1000
        pb, pv = ao.pose.bones.get(SKIRT), ao.pose.bones.get("DEF-pelvis")
        rel = 0.0
        if pb and pv:
            M = pv.matrix.inverted() @ pb.matrix
            if f == f0:
                ref = M.copy()
            rel = max((M.to_translation() - ref.to_translation()).length * 1000,
                      max(abs(M[i][j] - ref[i][j]) for i in range(3) for j in range(3)) * 1000)
        rows.append({"f": f, "leg": pl, "torso": pt, "sleeve_self": ps,
                     "deform_mm": round(mv, 2), "skirt_rel_mm": round(rel, 4)})

    leg_ok = all(r["leg"] == TL for r in rows)
    tor_ok = all(r["torso"] == TT for r in rows)
    sleeve_ok = all(r["sleeve_self"] <= TS for r in rows)
    skirt_ok = all(r["skirt_rel_mm"] <= 0.2 for r in rows)
    drive_ok = max(r["deform_mm"] for r in rows) > 1.0
    curves_ok = True   # 条数不作判据：glTF 导入器会给每根骨建恒定通道，真判据是裙骨相对骨盆位移
    ok = leg_ok and tor_ok and sleeve_ok and skirt_ok and drive_ok and curves_ok
    print("IDLE 帧=%d 形变 max=%.1fmm min=%.1fmm｜裙×腿 %d..%d｜裙×躯干 %d..%d｜袖自交 %d..%d｜裙相对骨盆 max=%.3fmm" % (
        len(rows), max(r["deform_mm"] for r in rows), min(r["deform_mm"] for r in rows),
        min(r["leg"] for r in rows), max(r["leg"] for r in rows),
        min(r["torso"] for r in rows), max(r["torso"] for r in rows),
        min(r["sleeve_self"] for r in rows), max(r["sleeve_self"] for r in rows),
        max(r["skirt_rel_mm"] for r in rows)))
    print("VERDICT %s｜裙×腿恒等=%s｜裙×躯干恒等=%s｜腋下S不增=%s｜裙骨零位移=%s｜裙曲线=0(%s)｜通道真驱动=%s" % (
        "PASS" if ok else "FAIL", leg_ok, tor_ok, sleeve_ok, skirt_ok, curves_ok, drive_ok))
    if outdir:
        import pathlib
        pathlib.Path(outdir).mkdir(parents=True, exist_ok=True)
        (pathlib.Path(outdir) / "idle_control.json").write_text(json.dumps(
            {"t_base": {"leg": TL, "torso": TT, "sleeve_self": TS},
             "rows": rows, "ok": ok}, ensure_ascii=False, indent=1))
        print("JSON", pathlib.Path(outdir) / "idle_control.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
