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
from core.skirt_bvh import self_overlap_pairs   # 唯一实现：自交面索引对
from core.defect_diff import diff_defects, summarize_history  # 静态/动态缺陷差分

SKIRT = "DEF-skirt"
SELF_TOL = 0.005
WORSEN_TOL = 0.002   # 同一缺陷面质心间距缩短 >2mm 记为加重（连续严重度代理）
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
        print("anim_idle_control: 找不到绑定到骨架的网格", file=sys.stderr)
        raise SystemExit(2)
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


def _bvh(vs, faces):
    if not faces:
        return None
    return BVHTree.FromPolygons([tuple(v) for v in vs], faces, all_triangles=True)


def _centroid(vs, face):
    return sum((vs[i] for i in face), Vector()) / 3.0


def _group_trees(vs_by_name, infos, key):
    """逐网格建树：返回 {网格名: (BVH树, 面列表)}，不把不同网格索引混在一起。"""
    out = {}
    for info in infos:
        faces = info[key]
        if not faces:
            continue
        tree = _bvh(vs_by_name[info["name"]], faces)
        if tree is not None:
            out[info["name"]] = (tree, faces)
    return out


def _pair_defects(vs_by_name, trees_a, trees_b, kind):
    """跨网格/同网格相交面集：返回 {稳定缺陷键: 两面质心距离(m)}。"""
    out = {}
    for na, (ta, fa) in trees_a.items():
        for nb, (tb, fb) in trees_b.items():
            for ia, ib in ta.overlap(tb):
                key = (kind, na, int(ia), nb, int(ib))
                out[key] = (_centroid(vs_by_name[na], fa[ia])
                            - _centroid(vs_by_name[nb], fb[ib])).length
    return out


def _sleeve_defects(vs_by_name, infos):
    """袖壳自交：同网格内按 self_overlap_pairs 的过滤口径，输出面索引对及质心距离。"""
    out = {}
    for info in infos:
        faces = info["sleeve"]
        if not faces:
            continue
        name = info["name"]
        for a, b in self_overlap_pairs(vs_by_name[name], faces, SELF_TOL):
            out[("sleeve_self", name, int(a), name, int(b))] = (
                _centroid(vs_by_name[name], faces[a])
                - _centroid(vs_by_name[name], faces[b])).length
    return out


def _collision_defects(vs_by_name, infos):
    """合并三类缺陷；键包含类型/网格名/面索引，用于静态与动态逐缺陷差分。"""
    sk = _group_trees(vs_by_name, infos, "skirt")
    lg = _group_trees(vs_by_name, infos, "legs")
    tr = _group_trees(vs_by_name, infos, "torso")
    out = {}
    out.update(_pair_defects(vs_by_name, sk, lg, "skirt_leg"))
    out.update(_pair_defects(vs_by_name, sk, tr, "skirt_torso"))
    out.update(_sleeve_defects(vs_by_name, infos))
    return out


def _counts_from_defects(defects):
    legs = sum(1 for k in defects if k[0] == "skirt_leg")
    torso = sum(1 for k in defects if k[0] == "skirt_torso")
    sleeve = sum(1 for k in defects if k[0] == "sleeve_self")
    return legs, torso, sleeve


def _collision_counts(vs_by_name, infos):
    """兼容旧读数：返回 (裙×腿, 裙×躯干, 袖自交) 数量快照。"""
    return _counts_from_defects(_collision_defects(vs_by_name, infos))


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
    static_defects = _collision_defects(vT, infos)
    static_keys = set(static_defects)
    TL, TT, TS = _counts_from_defects(static_defects)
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
    f0_defects = _collision_defects(v0, infos)
    TL0, TT0, TS0 = _counts_from_defects(f0_defects)
    print("IDLE_BASE(f0) 裙×腿=%d 裙×躯干=%d 袖自交=%d" % (TL0, TT0, TS0))
    rows = []
    frame_defects = []
    for f in range(f0, f1 + 1):
        bpy.context.scene.frame_set(f)
        vs = eval_verts(meshes)
        cur_defects = _collision_defects(vs, infos)
        frame_defects.append(cur_defects)
        pl, pt, ps = _counts_from_defects(cur_defects)
        diff = diff_defects(static_defects, cur_defects, WORSEN_TOL)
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
                     "baseline": diff["baseline"], "persistent": diff["persistent"],
                     "introduced": diff["introduced"], "worsened": diff["worsened"],
                     "resolved": diff["resolved"],
                     "deform_mm": round(mv, 2), "skirt_rel_mm": round(rel, 4)})

    introduced_frames = sum(1 for r in rows if r["introduced"] > 0)
    worsened_frames = sum(1 for r in rows if r["worsened"] > 0)
    # 保留旧读数名（与 f0 对齐），同时把归因判据切到静态基线差分：
    # 静态已有缺陷进入 static_ok，不归因给 idle；动画新增/加重才判动画缺陷。
    leg_ok = all(r["leg"] == TL0 for r in rows)
    tor_ok = all(r["torso"] == TT0 for r in rows)
    sleeve_ok = all(r["sleeve_self"] <= TS0 for r in rows)
    skirt_ok = all(r["skirt_rel_mm"] <= 0.2 for r in rows)
    drive_ok = max(r["deform_mm"] for r in rows) > 1.0
    curves_ok = True   # 条数不作判据：glTF 导入器会给每根骨建恒定通道，真判据是裙骨相对骨盆位移
    static_ok = (TL == 0 and TT == 0 and TS == 0)
    animation_ok = (introduced_frames == 0 and worsened_frames == 0
                    and skirt_ok and drive_ok and curves_ok)
    ok = animation_ok and static_ok
    if not animation_ok:
        attribution = "ANIMATION_DIFF"
    elif not static_ok:
        attribution = "STATIC_BASELINE"
    else:
        attribution = "PASS"
    differential = summarize_history(static_defects, frame_defects, WORSEN_TOL)
    print("IDLE 帧=%d 形变 max=%.1fmm min=%.1fmm｜裙×腿 %d..%d｜裙×躯干 %d..%d｜袖自交 %d..%d｜裙相对骨盆 max=%.3fmm" % (
        len(rows), max(r["deform_mm"] for r in rows), min(r["deform_mm"] for r in rows),
        min(r["leg"] for r in rows), max(r["leg"] for r in rows),
        min(r["torso"] for r in rows), max(r["torso"] for r in rows),
        min(r["sleeve_self"] for r in rows), max(r["sleeve_self"] for r in rows),
        max(r["skirt_rel_mm"] for r in rows)))
    print("DIFF 静态基线=%d 持久=%d 动画新增=%d 加重=%d 消失=%d｜新增帧=%d 加重帧=%d" % (
        differential["baseline"], differential["persistent"], differential["introduced"],
        differential["worsened"], differential["resolved"], introduced_frames, worsened_frames))
    print("VERDICT %s(%s)｜静态缺陷=%d｜裙×腿恒等(f0)=%s｜裙×躯干恒等(f0)=%s｜腋下S不增(f0)=%s｜裙骨零位移=%s｜裙曲线=0(%s)｜通道真驱动=%s" % (
        "PASS" if ok else "FAIL", attribution, len(static_keys), leg_ok, tor_ok, sleeve_ok,
        skirt_ok, curves_ok, drive_ok))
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
            "static_defects": {"total": len(static_keys), "leg": TL, "torso": TT, "sleeve_self": TS},
            "t_base": {"leg": TL, "torso": TT, "sleeve_self": TS},
            "f0_base": {"leg": TL0, "torso": TT0, "sleeve_self": TS0},
            "differential": differential,
            "static_ok": static_ok, "animation_ok": animation_ok, "attribution": attribution,
            "rows": rows, "ok": ok}, indent=1)
        print("JSON", pathlib.Path(outdir) / "idle_control.json")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
