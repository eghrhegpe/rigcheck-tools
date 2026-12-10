# -*- coding: utf-8 -*-
"""hip_anchor_probe.py — 大腿顶骨有没有锚到臀部曲线：髋屈逐档量「髋褶间隙 + 膝高 + 转轴高」

用户判断："大腿顶骨部分没锚点到腰部曲线的臀部，导致膝盖也下移了"。
这句话拆成三个可量的东西：
    PIVOT   转轴（DEF-thigh 头）相对大腿顶面 / 骨盆底的高度差 —— 转轴偏低会让整条腿看上去往下沉
    CREASE  髋褶间隙：腿面与盆面在髋部的最小距离，随髋屈是否张开（张开=没锚住）
    BUTTOCK 臀部区域（骨盆底以上、腿后方）有多少顶点被腿骨认领 —— 被认走=臀部跟着腿走，褶子塌陷
    KNEE    膝骨世界高度，随髋屈的位移（用户说"膝盖下移"）

用法：
    $RIGCHECK_BLENDER -b -P hip_anchor_probe.py -- <rigged.glb> [--out DIR] [--render DIR]
"""
import bpy
import sys
import json
import math
import pathlib
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

LEGS = ("DEF-thigh.", "DEF-shin.", "DEF-foot.")
PELV = ("DEF-pelvis", "DEF-spine")
ANGLES = [0, 15, 30, 45, 60]


def load(path):
    for o in list(bpy.data.objects):
        if o.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.import_scene.gltf(filepath=path)
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    ao = [x for x in bpy.context.scene.objects if x.type == "ARMATURE"][0]
    gi = {g.index: g.name for g in o.vertex_groups}
    dom, w = [], []
    for v in o.data.vertices:
        b, bw = "", -1.0
        gw = {}
        for g in v.groups:
            gw[gi.get(g.group, "")] = g.weight
            if g.weight > bw:
                bw, b = g.weight, gi.get(g.group, "")
        dom.append(b)
        w.append(gw)
    return o, ao, dom, w


def evald(o):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = o.evaluated_get(dg)
    m = ev.to_mesh()
    wm = ev.matrix_world
    vs = [wm @ v.co.copy() for v in m.vertices]
    m.calc_loop_triangles()
    tris = [tuple(t.vertices) for t in m.loop_triangles]
    ev.to_mesh_clear()
    return vs, tris


def hinge(ao, name, deg, axis=(0, 1, 0)):
    pb = ao.pose.bones.get(name)
    if not pb:
        return
    M = ao.matrix_world @ pb.matrix
    h = M.to_translation()
    R = Matrix.Rotation(math.radians(deg), 4, Vector(axis))
    pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(h) @ R @ Matrix.Translation(-h) @ M)
    bpy.context.view_layer.update()


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src = argv[0]
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    rdir = argv[argv.index("--render") + 1] if "--render" in argv else None
    o, ao, dom, wts = load(src)
    rest = [v.co.copy() for v in o.data.vertices]
    me = o.data
    me.calc_loop_triangles()
    tris0 = [tuple(t.vertices) for t in me.loop_triangles]

    hip = {s: (ao.matrix_world @ ao.pose.bones["DEF-thigh." + s].matrix).to_translation() for s in "LR"}
    knee = {s: (ao.matrix_world @ ao.pose.bones["DEF-shin." + s].matrix).to_translation() for s in "LR"}
    thigh_v = {s: [i for i, d in enumerate(dom) if d == "DEF-thigh." + s] for s in "LR"}
    top = {s: max(rest[i].z for i in thigh_v[s]) for s in "LR"}
    pelv_v = [i for i, d in enumerate(dom) if d.startswith(PELV)]
    pelv_low = min(rest[i].z for i in pelv_v)
    print("PIVOT L: 髋骨 z=%.3f｜大腿顶面 z=%.3f｜骨盆最低 z=%.3f｜腕差(顶-骨)=%.0fmm｜骨-盆底=%.0fmm" % (
        hip["L"].z, top["L"], pelv_low, (top["L"] - hip["L"].z) * 1000, (hip["L"].z - pelv_low) * 1000))

    # 臀部区域：骨盆顶点里「腿后方/下方」那一片（髋下方 8cm 内、x 在髋之后）
    bx = hip["L"].x
    buttock = [i for i in pelv_v if rest[i].z < hip["L"].z + 0.06 and rest[i].x < bx + 0.10]
    print("BUTTOCK 区域顶点 %d｜其中被腿骨主导 %d（%.0f%%）｜有腿骨权重(>0.1) %d" % (
        len(buttock),
        sum(1 for i in buttock if dom[i].startswith(LEGS)),
        100.0 * sum(1 for i in buttock if dom[i].startswith(LEGS)) / max(1, len(buttock)),
        sum(1 for i in buttock if sum(v for k, v in wts[i].items() if k.startswith(LEGS)) > 0.1)))

    # 大腿顶 4cm 那一圈有没有骨盆权重（锚点 = 顶面跟骨盆走一部分）
    ring = [i for s in "LR" for i in thigh_v[s] if rest[i].z > top[s] - 0.04]
    mixed = [i for i in ring if sum(v for k, v in wts[i].items() if k.startswith(PELV)) > 0.05]
    print("TOPRING 大腿顶 4cm 顶点 %d｜带骨盆权重(>0.05) %d（%.0f%%）" % (
        len(ring), len(mixed), 100.0 * len(mixed) / max(1, len(ring))))

    rows = []
    for ang in ANGLES:
        for pb in ao.pose.bones:
            pb.matrix_basis = Matrix.Identity(4)
        bpy.context.view_layer.update()
        hinge(ao, "DEF-thigh.L", -ang)
        vs, tris = evald(o)
        tf = [t for t in tris if all(dom[i].startswith("DEF-thigh.L") for i in t)]
        pf = [t for t in tris if all(dom[i].startswith(PELV) for i in t)]
        bT = BVHTree.FromPolygons([tuple(v) for v in vs], tf, all_triangles=True)
        bP = BVHTree.FromPolygons([tuple(v) for v in vs], pf, all_triangles=True)
        # 髋褶间隙：腿面靠近髋的那圈点到盆面的最小距离
        near = [i for i in thigh_v["L"] if rest[i].z > top["L"] - 0.12]
        gap = min((bP.find_nearest(vs[i])[3] for i in near), default=-1)
        # 腿面最高点（顶面）在姿下的高度：锚住的话它不该跟着屈走太多
        vs_top = max(vs[i].z for i in thigh_v["L"])
        kn = (ao.matrix_world @ ao.pose.bones["DEF-shin.L"].matrix).to_translation()
        rows.append({"flex": ang, "crease_gap_mm": round(gap * 1000, 1),
                     "thigh_top_z": round(vs_top, 3), "knee_z": round(kn.z, 3),
                     "knee_x": round(kn.x, 3)})
        print("FLEX %2d° 髋褶间隙 %6.1fmm｜大腿顶面 z=%.3f（Δ%+.0fmm）｜膝 z=%.3f（Δ%+.0fmm）x=%.3f" % (
            ang, gap * 1000, vs_top, (vs_top - rows[0]["thigh_top_z"]) * 1000,
            kn.z, (kn.z - rows[0]["knee_z"]) * 1000, kn.x))

    if outdir:
        p = pathlib.Path(outdir)
        p.mkdir(parents=True, exist_ok=True)
        (p / "hip_anchor.json").write_text(json.dumps({
            "pivot": {"hip_z": round(hip["L"].z, 3), "thigh_top_z": round(top["L"], 3),
                      "pelvis_low_z": round(pelv_low, 3),
                      "top_minus_pivot_mm": round((top["L"] - hip["L"].z) * 1000, 1)},
            "buttock_verts": len(buttock),
            "buttock_leg_share": round(100.0 * sum(1 for i in buttock if dom[i].startswith(LEGS)) / max(1, len(buttock)), 1),
            "topring_mixed": len(mixed), "topring_total": len(ring),
            "rows": rows}, ensure_ascii=False, indent=1))
        print("JSON", p / "hip_anchor.json")


if __name__ == "__main__":
    main()
