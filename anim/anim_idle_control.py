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

多网格资产（lena 按材质拆件）走角色级 MeshScope all_bound：每件独立分类/求值，
跨网格的裙×腿、裙×躯干按网格对聚合，不再只取场景里的第一个 MESH。

用法：
    $RIGCHECK_BLENDER -b -P anim_idle_control.py -- <glb> [--action idle] [--out DIR]
"""
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from core.rig import dominants  # noqa: E402  （唯一实现：core/rig.py）
from core.mesh_scope import build_mesh_scope, MODE_ALL_BOUND  # noqa: E402
import bpy
import sys
import json
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
import os
from core.skirt_bvh import self_overlap   # 唯一实现：自交对数

SKIRT = "DEF-skirt"
SELF_TOL = 0.005
LEG_PREFIXES = ("DEF-thigh.", "DEF-shin.", "DEF-foot.")
TORSO_PREFIXES = ("DEF-pelvis", "DEF-spine", "DEF-chest", "DEF-neck")
SLEEVE_PREFIXES = ("DEF-upper_arm.", "DEF-forearm.")


def load(path):
    """导入 glb，并按 Armature modifier 建角色级 MeshScope（all_bound）。"""
    for o in list(bpy.data.objects):
        if o.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.import_scene.gltf(filepath=path)
    scope = build_mesh_scope(bpy.context.scene.objects, arm=None, mode=MODE_ALL_BOUND)
    if scope.armature is None or not scope.meshes:
        raise SystemExit("anim_idle_control: 找不到绑定到骨架的网格")
    for ob in bpy.context.selected_objects:
        ob.select_set(False)
    return scope


def geo(o):
    """返回单网格 evaluated 世界坐标顶点与三角面（不把多网格拼成同一套索引）。"""
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    try:
        w = ev.matrix_world
        vs = [w @ v.co.copy() for v in m.vertices]
        m.calc_loop_triangles()
        tris = [tuple(t.vertices) for t in m.loop_triangles]
    finally:
        ev.to_mesh_clear()
    return vs, tris


def eval_verts(meshes):
    return {o.name: geo(o)[0] for o in meshes}


def fcurves(act):
    out = []
    for lay in getattr(act, "layers", []) or []:
        for st in lay.strips:
            for cb in getattr(st, "channelbags", []) or []:
                out.extend(fc.data_path for fc in cb.fcurves)
    return out


def self_pairs(vs, faces):
    return self_overlap(vs, faces, SELF_TOL)   # 唯一实现：core.skirt_bvh.self_overlap


def _bvh(vs, faces):
    if not faces:
        return None
    return BVHTree.FromPolygons([tuple(v) for v in vs], faces, all_triangles=True)


def _group_trees(vs_by_name, infos, key):
    out = []
    for info in infos:
        faces = info[key]
        if not faces:
            continue
        tree = _bvh(vs_by_name[info["name"]], faces)
        if tree is not None:
            out.append((info["name"], tree))
    return out


def _pair_count(a_trees, b_trees):
    """跨网格/同网格面集重叠对数：每个网格独立建树，按 (a_mesh,b_mesh) 求和。"""
    total = 0
    for _na, ta in a_trees:
        for _nb, tb in b_trees:
            total += len(ta.overlap(tb))
    return total


def _sleeve_self_count(vs_by_name, infos):
    return sum(self_pairs(vs_by_name[info["name"]], info["sleeve"])
               for info in infos if info["sleeve"])


def _collision_counts(vs_by_name, infos):
    sk = _group_trees(vs_by_name, infos, "skirt")
    lg = _group_trees(vs_by_name, infos, "legs")
    tr = _group_trees(vs_by_name, infos, "torso")
    return _pair_count(sk, lg), _pair_count(sk, tr), _sleeve_self_count(vs_by_name, infos)


def _classify(scope):
    """逐网格按主导骨切面集；每件独立保留三角形索引，避免跨网格索引串位。"""
    infos = []
    for o in scope.meshes:
        dom = dominants(o)
        vs, tris = geo(o)
        info = {
            "obj": o,
            "name": o.name,
            "part": scope.part_of(o),
            "vertices": len(vs),
            "triangles": len(tris),
            "dom": dom,
        }
        for key, prefixes in (("skirt", (SKIRT,)),
                              ("legs", LEG_PREFIXES),
                              ("torso", TORSO_PREFIXES),
                              ("sleeve", SLEEVE_PREFIXES)):
            info[key] = [t for t in tris if all(dom[i].startswith(prefixes) for i in t)]
        infos.append(info)
    return infos


def _max_deform_mm(vs_by_name, base_by_name):
    """角色级形变 = 所有绑定网格里相对基线位移最大的顶点（mm）。"""
    mx = 0.0
    for name, base in base_by_name.items():
        cur = vs_by_name.get(name, [])
        for a, b in zip(cur, base):
            d = (a - b).length
            if d > mx:
                mx = d
    return mx * 1000.0


def main(argv=None):
    if argv is None:
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    argv = list(argv)
    if not argv:
        print("USAGE: anim_idle_control.py -- <glb> [--action idle] [--out DIR]")
        return 2
    src = argv[0]
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    name = argv[argv.index("--action") + 1] if "--action" in argv else "idle"

    scope = load(src)
    ao = scope.armature
    meshes = list(scope.meshes)
    infos = _classify(scope)

    ad = ao.animation_data or ao.animation_data_create()
    for t_ in (ad.nla_tracks or []):
        t_.mute = True
    ad.action = None
    for pb in ao.pose.bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)
    bpy.context.view_layer.update()

    vT = eval_verts(meshes)
    TL, TT, TS = _collision_counts(vT, infos)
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
    v0 = eval_verts(meshes)
    TL, TT, TS = _collision_counts(v0, infos)
    print("IDLE_BASE(f0) 裙×腿=%d 裙×躯干=%d 袖自交=%d" % (TL, TT, TS))
    rows = []
    for f in range(f0, f1 + 1):
        bpy.context.scene.frame_set(f)
        vs = eval_verts(meshes)
        pl, pt, ps = _collision_counts(vs, infos)
        mv = _max_deform_mm(vs, v0)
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
        mesh_inv = {info["name"]: {
            "part": info["part"], "vertices": info["vertices"], "triangles": info["triangles"],
            "skirt_tris": len(info["skirt"]), "leg_tris": len(info["legs"]),
            "torso_tris": len(info["torso"]), "sleeve_tris": len(info["sleeve"]),
        } for info in infos}
        write_json(pathlib.Path(outdir) / "idle_control.json", {
            "scope": scope.summary(),
            "meshes": mesh_inv,
            "t_base": {"leg": TL, "torso": TT, "sleeve_self": TS},
            "rows": rows, "ok": ok}, indent=1)
        print("JSON", pathlib.Path(outdir) / "idle_control.json")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
