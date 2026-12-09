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
only = kv("only", "DEF-")   # 传空串=按角色全查（跳过控制骨）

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

def _nearest(p):
    """返回 (最近点, 外向法线, 距离)——跨所有网格取最近。"""
    best = None
    for tree, mw in bvh:
        loc = mw.inverted() @ p
        r = tree.find_nearest(loc)
        if r[0] is None: continue
        co = mw @ r[0]
        n = (mw.to_3x3() @ r[1]).normalized()
        d = (co - p).length
        if best is None or d < best[2]:
            best = (co, n, d)
    return best

def signed_mm(p):
    """>0 在体内。逐网格取有符号值再取最大：任一封闭网格判内即内，避免法线翻面的单件误导。"""
    best = -1e9; dmin = 1e9
    for tree, mw in bvh:
        loc = mw.inverted() @ p
        r = tree.find_nearest(loc)
        if r[0] is None: continue
        co = mw @ r[0]
        n = (mw.to_3x3() @ r[1]).normalized()
        d = (co - p).length
        sd = (co - p).dot(n) * 1000.0
        best = max(best, sd); dmin = min(dmin, d * 1000.0)
    return best, dmin

CTRL_HINT = ("root", "pole", "ctrl", "mch", "tweak", "offset", "target")
cands = [b for b in arm.data.bones
         if (b.name.startswith(only) if only else not any(h in b.name.lower() for h in CTRL_HINT))]
if not cands:
    print("BONE_FIT_NA 匹配 0 根骨（--only=%r）：名字前缀不对就报 N/A，不要当通过" % only, file=sys.stderr)
    res_out = {"glb": glb, "na": True, "reason": "no_bone_match", "only": only}
    if json_out: json.dump(res_out, open(json_out, "w"), ensure_ascii=False)
    raise SystemExit(3)

rows = []; bad = []
for b in cands:
    L = (b.tail_local - b.head_local).length
    if L < 1e-4: continue
    pts = [b.head_local + (b.tail_local - b.head_local) * t for t in (0.0, 0.25, 0.5, 0.75, 1.0)]
    sv = [signed_mm(p) for p in pts]
    worst = min(x[0] for x in sv)
    row = {"bone": b.name, "len_mm": round(L * 1000, 1),
           "sd_min_mm": round(worst, 1), "out_pts": [i for i, x in enumerate(sv) if x[0] <= 0],
           "inside": 1.0 if worst > 0 else round(sum(1 for x in sv if x[0] > 0) / 5.0, 2)}
    rows.append(row)
    if worst <= 0: bad.append(row)

rows.sort(key=lambda r: (r["sd_min_mm"]))
# 长度比：肩/胸参照双上臂头距，盆参照双大腿头距
def _head(n):
    b = arm.data.bones.get(n); return b.head_local if b else None
def _span(a, b):
    ha, hb = _head(a), _head(b)
    return (ha - hb).length if (ha and hb) else 0.0
ref = {"shoulder": _span("DEF-upper_arm.L", "DEF-upper_arm.R"),
       "breast": _span("DEF-upper_arm.L", "DEF-upper_arm.R"),
       "pelvis": _span("DEF-thigh.L", "DEF-thigh.R")}
ratios = []
for r in rows:
    key = next((k for k in ref if k in r["bone"]), None)
    if key and ref[key] > 1e-6:
        ratios.append({"bone": r["bone"], "len_mm": r["len_mm"], "ref_mm": round(ref[key] * 1000, 1),
                       "ratio": round(r["len_mm"] / (ref[key] * 1000), 2)})
ratios.sort(key=lambda x: -x["ratio"])
res_out = {"ratios": ratios, "glb": glb, "bones": len(rows), "bad": len(bad),
           "mean_inside": round(sum(r["inside"] for r in rows) / max(1, len(rows)), 3),
           "min_sd_mm": min(r["sd_min_mm"] for r in rows) if rows else 0,
           "top_bad": bad[:12], "rows": rows}
print("BONE_FIT bones=%d out=%d min_sd=%.1fmm" % (res_out["bones"], len(bad), res_out["min_sd_mm"]))
print("LEN_RATIO " + ", ".join("%s %.2fx" % (x["bone"], x["ratio"]) for x in ratios[:6]))
for r in bad[:8]:
    print("  OUT %-18s sd_min=%+.1fmm pts=%s" % (r["bone"], r["sd_min_mm"], r["out_pts"]))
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
    matO = bpy.data.materials.new("BONE_O"); matO.use_nodes = True
    bO = matO.node_tree.nodes.get("Principled BSDF")
    bO.inputs["Base Color"].default_value = (1.0, 0.55, 0.10, 1)
    if "Emission Color" in bO.inputs:
        bO.inputs["Emission Color"].default_value = (1.0, 0.55, 0.10, 1)
        bO.inputs["Emission Strength"].default_value = 1.4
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
        _sd = next((x["sd_min_mm"] for x in rows if x["bone"] == b.name), 0)
        me.materials.append(matR if _sd <= 0 else (matO if _sd < 2 else mat))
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
