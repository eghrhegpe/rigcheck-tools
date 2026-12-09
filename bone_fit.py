# -*- coding: utf-8 -*-
"""bone_fit.py — 骨架贴合人体检查：骨头在网格内吗、离表面多近、有没有戳出

    blender -b -P _rigcheck/bone_fit.py -- --glb x.glb [--json out.json] \
        [--render DIR] [--views side,front] [--res 800] [--only DEF-]

判据（都按 rest/零姿势，不做形变）：
  1) inside：沿骨取头/中/尾 5 个采样点，六向射线奇偶投票，多数判在内=1；
  2) clearance：该点到最近表面的距离（mm），<2mm 记“贴边”，负值不可能（用投票判外）；
  3) 戳出：任一采样点判外，列骨名与位置。
输出：每骨一行 + 汇总；--render 出“骨管叠加”图（体内骨被身体挡住，戳出的才看得见）。
"""
import bpy, bmesh, os, sys, json, math
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def kv(k, d=""): return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d
def flag(k): return ("--" + k) in argv

glb = kv("glb", "")
if not glb:
    print("NEED_GLB", file=sys.stderr)
    raise SystemExit(2)
json_out = kv("json", "")
render_dir = kv("render", "")
views = [v.strip() for v in kv("views", "side").split(",") if v.strip()]
res = int(kv("res", "800"))
flag_long = float(kv("flag-long", "300"))   # 骨长阈值(mm)：超过画红管，正常绿管
only = kv("only", "DEF-")

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
if arm.animation_data: arm.animation_data_clear()
for pb in arm.pose.bones:
    pb.rotation_mode = "XYZ"; pb.rotation_euler = (0, 0, 0)
    pb.rotation_quaternion = (1, 0, 0, 0)
arm.data.pose_position = "POSE"
bpy.context.view_layer.update()

meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 0]
from mathutils.bvhtree import BVHTree
bvh = []
dg = bpy.context.evaluated_depsgraph_get()
for o in meshes:
    e = o.evaluated_get(dg)
    m = e.to_mesh()
    bm = bmesh.new(); bm.from_mesh(m)
    bvh.append((BVHTree.FromBMesh(bm), o.matrix_world.copy()))
    bm.free(); e.to_mesh_clear()

DIRS = [Vector((1,0,0)), Vector((-1,0,0)), Vector((0,1,0)), Vector((0,-1,0)), Vector((0,0,1)), Vector((0,0,-1))]
def inside(p):
    votes = 0
    for d in DIRS:
        hits = 0; o = p.copy()
        for _ in range(8):
            best = None
            for tree, mw in bvh:
                loc = mw.inverted() @ o
                r = tree.ray_cast(loc, mw.inverted().to_3x3() @ d)
                if r[0] is not None:
                    dist = (r[0] - loc).length
                    if best is None or dist < best[0]:
                        best = (dist, mw @ r[0])
            if best is None: break
            hits += 1; o = best[1] + d * 1e-5
        if hits % 2 == 1: votes += 1
    return votes >= 4

def clearance(p):
    best = 1e9
    for tree, mw in bvh:
        loc = mw.inverted() @ p
        r = tree.find_nearest(loc)
        if r[0] is not None:
            best = min(best, (mw @ r[0] - p).length)
    return best

rows = []; bad = []
for b in arm.data.bones:
    if only and not b.name.startswith(only): continue
    L = (b.tail_local - b.head_local).length
    if L < 1e-4: continue
    pts = [b.head_local + (b.tail_local - b.head_local) * t for t in (0.0, 0.25, 0.5, 0.75, 1.0)]
    ins = [inside(p) for p in pts]
    cl = [clearance(p) for p in pts]
    ratio = sum(ins) / len(ins)
    row = {"bone": b.name, "len_mm": round(L * 1000, 1), "inside": round(ratio, 2),
           "min_clear_mm": round(min(cl) * 1000, 1), "out_pts": [i for i, v in enumerate(ins) if not v]}
    rows.append(row)
    if ratio < 1: bad.append(row)

rows.sort(key=lambda r: (r["inside"], r["min_clear_mm"]))
res_out = {"glb": glb, "bones": len(rows), "bad": len(bad),
           "mean_inside": round(sum(r["inside"] for r in rows) / max(1, len(rows)), 3),
           "min_clear_mm": min(r["min_clear_mm"] for r in rows) if rows else 0,
           "top_bad": bad[:12], "rows": rows}
print("BONE_FIT bones=%d bad=%d mean_inside=%.2f min_clear=%.1fmm"
      % (res_out["bones"], len(bad), res_out["mean_inside"], res_out["min_clear_mm"]))
for r in bad[:8]:
    print("  OUT %-18s inside=%.2f clear=%.1fmm pts=%s" % (r["bone"], r["inside"], r["min_clear_mm"], r["out_pts"]))
if json_out:
    json.dump(res_out, open(json_out, "w"), ensure_ascii=False)

if render_dir:
    os.makedirs(render_dir, exist_ok=True)
    mat = bpy.data.materials.new("BONE_mat"); mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.05, 1.0, 0.25, 1)
    if "Emission Color" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = (0.05, 1.0, 0.25, 1)
        bsdf.inputs["Emission Strength"].default_value = 1.5
    matR = bpy.data.materials.new("BONE_R"); matR.use_nodes = True
    bR = matR.node_tree.nodes.get("Principled BSDF")
    bR.inputs["Base Color"].default_value = (1.0, 0.12, 0.08, 1)
    if "Emission Color" in bR.inputs:
        bR.inputs["Emission Color"].default_value = (1.0, 0.12, 0.08, 1)
        bR.inputs["Emission Strength"].default_value = 1.5
    for o in meshes:
        o.data.materials.clear()
        m2 = bpy.data.materials.new(o.name + "_clay"); m2.use_nodes = True
        b = m2.node_tree.nodes.get("Principled BSDF")
        b.inputs["Base Color"].default_value = (0.62, 0.62, 0.64, 1)
        b.inputs["Roughness"].default_value = 0.9
        o.data.materials.append(m2)
    for b in arm.data.bones:
        if only and not b.name.startswith(only): continue
        h = b.head_local; t = b.tail_local; L = (t - h).length
        if L < 1e-4: continue
        me = bpy.data.meshes.new("B_" + b.name)
        bm = bmesh.new(); bmesh.ops.create_cone(bm, cap_ends=True, segments=6, radius1=0.0035, radius2=0.0035, depth=L)
        bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, L / 2))
        bm.to_mesh(me); bm.free()
        ob = bpy.data.objects.new("B_" + b.name, me)
        ob.matrix_world = arm.matrix_world @ (b.matrix_local.to_quaternion().to_matrix().to_4x4())
        ob.location = arm.matrix_world @ (h + (t - h).normalized() * 0) if False else ob.location
        # 用骨矩阵：骨局部 +Z 对齐 head->tail，位置取 head
        q = (t - h).to_track_quat("Z", "Y")
        ob.matrix_world = arm.matrix_world @ (Matrix := __import__("mathutils").Matrix.Translation(h) @ q.to_matrix().to_4x4())
        me.materials.append(matR if L * 1000 > flag_long else mat)
        bpy.context.collection.objects.link(ob)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.resolution_x = res; sc.render.resolution_y = res
    w = bpy.data.worlds.get("World") or bpy.data.worlds.new("World"); sc.world = w
    w.use_nodes = True; w.node_tree.nodes["Background"].inputs[0].default_value = (0.09, 0.10, 0.115, 1)
    for nm, loc, en in (("K", (0.9, -1.1, 0.9), 60), ("F", (-1.2, -0.6, 0.6), 25)):
        lt = bpy.data.lights.new(nm, "AREA"); lt.energy = en; lt.size = 1.4
        lo = bpy.data.objects.new(nm, lt); lo.location = loc; bpy.context.collection.objects.link(lo)
    cam_d = bpy.data.cameras.new("C"); cam_d.lens = 50
    cam = bpy.data.objects.new("C", cam_d); bpy.context.collection.objects.link(cam); sc.camera = cam
    pts = [arm.matrix_world @ v.co for o in meshes for v in o.data.vertices]
    c = sum(pts, Vector()) / len(pts)
    hz = max(p.z for p in pts)
    for v in views:
        base = math.radians(90 if v == "side" else 0)
        dirv = Vector((math.sin(base), -math.cos(base), 0.12)).normalized()
        cam.location = c + dirv * 2.6
        cam.rotation_euler = (c - cam.location).to_track_quat("-Z", "Y").to_euler()
        sc.render.filepath = os.path.join(render_dir, "bone_fit_%s.png" % v)
        bpy.ops.render.render(write_still=True)
        print("SHOT", sc.render.filepath)
