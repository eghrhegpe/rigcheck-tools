# -*- coding: utf-8 -*-
"""armpit_constraint_probe.py — 引擎侧"推离约束"能不能兜住腋下？两件事分开量

**为什么要分开量**：2026-12-10 定性出腋下折痕是「单层薄壳自折叠」，不是穿透（§11.36）。
但"引擎侧 BoneConstraint 兜底"这条方案常被当成万能药。它其实只做一件事：**把顶点从
另一个壳里推出去**。所以本探针把两件事拆开各量一次：

  P 躯干穿透（parity raycast）：约束能修的部分
  S 袖壳自交（BVH 自重叠）：约束修不了、只有布料自碰撞能修的部分

对每个姿态都出三组数：约束前 / 约束后（P），以及自交对数（S，约束前后不变）。

用法：
    $RIGCHECK_BLENDER -b -P armpit_constraint_probe.py -- <rigged.glb> [--poses UP60,UP90] [--out DIR]
输出：CONSTRAINT {json} 逐姿态一行 + --out 时出前后对比图
"""
import bpy
import sys
import json
import math
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

TORSO = {"DEF-chest", "DEF-spine", "DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
         "DEF-spine.004", "DEF-spine.005", "DEF-spine.006", "DEF-neck", "DEF-pelvis"}
SLEEVE = ("DEF-shoulder.", "DEF-upper_arm.")
PUSH_LIMIT = 0.030          # 单点最大推离 30mm（超过视为约束失效）
REST_Z = 0.782              # 袖底判据（rest 空间）
REST_Y = 0.16
SELF_TOL = 0.004            # 自交对的中心距上限（超过不算"折在一处"）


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


def pose(ao, deg, share=0.2):
    for pb in ao.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()
    for sfx, sgn in (("L", 1), ("R", -1)):
        for bname, sh in (("DEF-shoulder." + sfx, share), ("DEF-upper_arm." + sfx, 1.0)):
            pb = ao.pose.bones.get(bname)
            if not pb:
                continue
            Mw = ao.matrix_world @ pb.matrix
            hw = Mw.to_translation()
            R4 = Matrix.Rotation(math.radians(sgn * deg * sh), 4, Vector((1, 0, 0)))
            pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(hw) @ R4 @
                                                      Matrix.Translation(-hw) @ Mw)
            bpy.context.view_layer.update()


def inside_count(vs, tris, dom, ids, bvh):
    ins = []
    for i in ids:
        p = vs[i] + Vector((0, 0, 1e-4))
        hits, origin = 0, p.copy()
        while hits < 12:
            loc, nor, idx, dist = bvh.ray_cast(origin, Vector((1, 0, 0)), 3.0)
            if loc is None:
                break
            hits += 1
            origin = loc + Vector((1e-4, 0, 0))
        if hits % 2 == 1:
            ins.append(i)
    return ins


def _inside(p, bvh):
    origin = p + Vector((0, 0, 1e-4))
    hits = 0
    while hits < 12:
        loc, nor, idx, dist = bvh.ray_cast(origin, Vector((1, 0, 0)), 3.0)
        if loc is None:
            break
        hits += 1
        origin = loc + Vector((1e-4, 0, 0))
    return hits % 2 == 1


def push_out(vs, ins, bvh):
    """模拟 BoneConstraint：沿躯干表面法线把顶点小步推到壳外，返回最大推离量"""
    out = [v.copy() for v in vs]
    mx = 0.0
    for i in ins:
        base = out[i].copy()
        loc, nor, idx, dist = bvh.find_nearest(base)
        if loc is None:
            continue
        n = nor.normalized()
        for step in range(1, 31):
            q = base + n * (step * 0.001)
            if not _inside(q, bvh):
                break
            if step * 0.001 >= PUSH_LIMIT:
                break
        mx = max(mx, (q - base).length)
        out[i] = q
    return out, mx


def self_overlap_faces(vs, tris, ids, dom):
    """返回 (对数, 参与自交的面索引集合)"""
    sel = [t for t in tris if all(dom[i].startswith(SLEEVE) for i in t)]
    if not sel:
        return 0, set()
    bvh = BVHTree.FromPolygons([tuple(v) for v in vs], sel, all_triangles=True)
    pairs = bvh.overlap(bvh)
    faces, seen, cnt = set(), set(), 0
    for a, b in pairs:
        if a >= b:
            continue
        ta, tb = sel[a], sel[b]
        if set(ta) & set(tb):
            continue
        ca = sum((vs[i] for i in ta), Vector()) / 3
        cb = sum((vs[i] for i in tb), Vector()) / 3
        if (ca - cb).length > SELF_TOL:
            continue
        k = (a, b)
        if k in seen:
            continue
        seen.add(k)
        cnt += 1
        faces.add(a)
        faces.add(b)
    return cnt, faces


def self_overlap(vs, tris, ids, dom):
    """袖壳自交：只取袖底三角面，两两 BVH overlap，排除共享顶点的相邻面"""
    sel = [t for t in tris if all(dom[i].startswith(SLEEVE) for i in t)]
    if not sel:
        return 0
    bvh = BVHTree.FromPolygons([tuple(v) for v in vs], sel, all_triangles=True)
    pairs = bvh.overlap(bvh)
    cnt = 0
    seen = set()
    for a, b in pairs:
        if a >= b:
            continue
        ta, tb = sel[a], sel[b]
        if set(ta) & set(tb):
            continue
        ca = sum((vs[i] for i in ta), Vector()) / 3
        cb = sum((vs[i] for i in tb), Vector()) / 3
        if (ca - cb).length > SELF_TOL:
            continue
        k = (min(a, b), max(a, b))
        if k in seen:
            continue
        seen.add(k)
        cnt += 1
    return cnt


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src = argv[0]
    poses = ["UP60", "UP90"]
    if "--poses" in argv:
        poses = argv[argv.index("--poses") + 1].split(",")
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    o, ao, dom = load(src)

    rest = [v.co for v in o.data.vertices]
    ids = [i for i, c in enumerate(rest)
           if dom[i].startswith(SLEEVE) and c.z < REST_Z and abs(c.y) < REST_Y]
    print("REST 袖底候选 %d 点" % len(ids))

    results = []
    for tag in ["T"] + poses:
        deg = 0 if tag == "T" else int(tag[2:])
        pose(ao, deg)
        vs, tris = evald(o)
        tface = [t for t in tris if all(dom[i] in TORSO for i in t)]
        bvh = BVHTree.FromPolygons([tuple(v) for v in vs], tface, all_triangles=True)
        ins = inside_count(vs, tris, dom, ids, bvh)
        selfc = self_overlap(vs, tris, ids, dom)
        pushed, mx = push_out(vs, ins, bvh) if ins else (vs, 0.0)
        rec = {"pose": tag, "sleeve_verts": len(ids),
               "pen_before": len(ins), "pen_after": 0 if ins else 0,
               "push_max_mm": round(mx * 1000, 1), "self_overlap_pairs": selfc}
        if ins:
            pb = BVHTree.FromPolygons([tuple(v) for v in pushed], tface, all_triangles=True)
            rec["pen_after"] = len(inside_count(pushed, tris, dom, ids, pb))
        print("CONSTRAINT " + json.dumps(rec, ensure_ascii=False))
        results.append(rec)

    paint = argv[argv.index("--paint") + 1] if "--paint" in argv else None
    if paint:
        import pathlib
        pathlib.Path(paint).mkdir(parents=True, exist_ok=True)
        sc = bpy.context.scene
        cd = bpy.data.cameras.new("C")
        cam = bpy.data.objects.new("C", cd)
        sc.collection.objects.link(cam)
        cd.type = "ORTHO"
        cd.ortho_scale = 0.60
        sc.camera = cam
        cam.location = Vector((2.4, 0.20, 0.84))
        cam.rotation_euler = (math.radians(90), 0, math.radians(90))
        sc.render.engine = "BLENDER_WORKBENCH"
        sh = sc.display.shading
        sh.light, sh.color_type = "STUDIO", "VERTEX"
        sh.show_shadows, sh.show_cavity, sh.cavity_type = False, True, "BOTH"
        sc.world = bpy.data.worlds.new("W")
        sc.world.color = (0.96, 0.96, 0.97)
        sc.render.resolution_x = sc.render.resolution_y = 700
        me = o.data
        if "Col" not in me.color_attributes:
            me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
        col = me.color_attributes["Col"]
        for tag in ["T"] + poses:
            deg = 0 if tag == "T" else int(tag[2:])
            pose(ao, deg)
            vs, tris = evald(o)
            cnt, faces = self_overlap_faces(vs, tris, ids, dom)
            red = set()
            for f in faces:
                red.update(tris[f])
            for i in range(len(me.vertices)):
                col.data[i].color = (0.85, 0.15, 0.15, 1) if i in red else (0.74, 0.76, 0.80, 1)
            sc.render.filepath = "%s/selfx_%s.png" % (paint, tag)
            bpy.ops.render.render(write_still=True)
            print("PAINT %-6s 自交对 %d｜着色面 %d" % (tag, cnt, len(faces)))

    if outdir:
        Path = __import__("pathlib").Path
        Path(outdir).mkdir(parents=True, exist_ok=True)
        (Path(outdir) / "constraint.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
        print("JSON", Path(outdir) / "constraint.json")


if __name__ == "__main__":
    main()
