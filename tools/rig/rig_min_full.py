"""EXPERIMENT（v8 专用演示）—— 非通用建骨入口；通用入口见 run.py skelbuild / tools/rig/STANDARD.md。
v8 T 姿最小全身骨：13 组骨（pelvis/spine/chest/neck/head + 双臂三段 + 双腿三段 + 裙），
按几何规则赋权，出 T / A45 / 抬臂30 / 前摆30 四张正视图，用于看肩肘溶解与裙层表现。
用法: blender -b -P _rigcheck/rig_min_full.py -- <v8.obj> <outdir>
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, math, bmesh
from core.rig import new_bone  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.eval import evald as _evald  # noqa: E402  （唯一实现：core/eval.py）
from mathutils import Vector, Matrix

a = sys.argv[sys.argv.index("--") + 1:]
src, outd = a[0], a[1]
import os
BLEND = float(os.environ.get("BLEND", "0.030"))
bpy.ops.wm.read_factory_settings(use_empty=True)
if src.lower().endswith(".obj"): bpy.ops.wm.obj_import(filepath=src)
else: bpy.ops.import_scene.gltf(filepath=src)
o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
for ob in bpy.context.selected_objects: ob.select_set(False)
o.select_set(True); bpy.context.view_layer.objects.active = o
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
me = o.data; mw = o.matrix_world
# 焊接（UV/法线拆开的重复顶点会干扰权重与岛判定）
bm = bmesh.new(); bm.from_mesh(me)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
LOOP = int(os.environ.get("LOOP", "0"))
LOOPGAP = float(os.environ.get("LOOPGAP", "0.013"))
LOOPN = int(os.environ.get("LOOPN", "4"))
SPAN = float(os.environ.get("SPAN", "0.060"))
if LOOP:
    for sgn in (1, -1):
        for zc in [0.278 - SPAN/2 + (k+1)*SPAN/(LOOPN+1) for k in range(LOOPN)]:
            def inreg(v):
                return (v.co.y * sgn) > 0.15 and v.co.z > 0.68
            geo = [v for v in bm.verts if inreg(v)]
            geo += [e for e in bm.edges if inreg(e.verts[0]) and inreg(e.verts[1])]
            geo += [f for f in bm.faces if all(inreg(v) for v in f.verts)]
            if geo:
                bmesh.ops.bisect_plane(bm, geom=geo, plane_co=(0, sgn*zc, 0), plane_no=(0, sgn, 0), dist=1e-5)
                bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    print("LOOPS added n=%d span=%.3f" % (LOOPN*2, SPAN))
    BLEND = SPAN
bm.to_mesh(me); bm.free(); me.update()
co = [mw @ v.co for v in me.vertices]; n = len(co)
cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
H = max(c.z for c in co) - min(c.z for c in co)
LR = "Y"
def LRC(p): return p.y
# 裙岛（1 个）：z 0.45-0.63、rmax>=0.12、>=300 顶点
bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen = set(); isl = []
for f in bm.faces:
    if f.index in seen: continue
    st = [f]; seen.add(f.index); vs = set()
    while st:
        c = st.pop()
        for v in c.verts: vs.add(v.index)
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen: seen.add(nf.index); st.append(nf)
    isl.append(sorted(vs))
bm.free()
skirtV = set()
for vs in isl:
    zs = [co[i].z for i in vs]; rm = max(math.hypot(co[i].x-cx, co[i].y-cy) for i in vs)
    if len(vs) >= 300 and min(zs) > 0.42 and max(zs) < 0.68 and rm >= 0.12: skirtV |= set(vs)
print("SKIRT %d" % len(skirtV))

ad = bpy.data.armatures.new("FULL"); ao = bpy.data.objects.new("FULL", ad)
bpy.context.scene.collection.objects.link(ao); bpy.context.view_layer.objects.active = ao
bpy.ops.object.mode_set(mode="EDIT")
eb = ad.edit_bones

Z = lambda z: (0, 0, z)
pel = new_bone(eb, "DEF-pelvis", Z(0.42), Z(0.52))
sp  = new_bone(eb, "DEF-spine",  Z(0.52), Z(0.63), pel)
ch  = new_bone(eb, "DEF-chest",  Z(0.63), Z(0.74), sp)
nk  = new_bone(eb, "DEF-neck",   Z(0.74), Z(0.79), ch)
hd  = new_bone(eb, "DEF-head",   Z(0.79), Z(0.95), nk)
for s, sg in (("L", 1), ("R", -1)):
    sh = new_bone(eb, "DEF-shoulder."+s, (0, sg*0.030, 0.77), (0, sg*0.155, 0.77), ch)
    ua = new_bone(eb, "DEF-upper_arm."+s, (0, sg*0.155, 0.77), (0, sg*0.280, 0.77), sh)
    fa = new_bone(eb, "DEF-forearm."+s, (0, sg*0.280, 0.77), (0, sg*0.355, 0.77), ua)
    new_bone(eb, "DEF-hand."+s, (0, sg*0.355, 0.77), (0, sg*0.420, 0.77), fa)
    th = new_bone(eb, "DEF-thigh."+s, (0.01, sg*0.050, 0.42), (0.01, sg*0.050, 0.24), pel)
    sn = new_bone(eb, "DEF-shin."+s, (0.01, sg*0.050, 0.24), (0.01, sg*0.050, 0.07), th)
    new_bone(eb, "DEF-foot."+s, (0.01, sg*0.050, 0.07), (0.11, sg*0.050, 0.02), sn)
new_bone(eb, "DEF-skirt", Z(0.63), Z(0.45), pel)
bpy.ops.object.mode_set(mode="OBJECT")
print("BONES", len(ad.bones))

o.parent = ao
mod = o.modifiers.new("Armature", "ARMATURE"); mod.object = ao
NAMES = [b.name for b in ad.bones]
G = {nm: o.vertex_groups.new(name=nm) for nm in NAMES}

def add(nm, i, w):
    if w > 1e-4: G[nm].add([i], min(1.0, w), "REPLACE")

def ramp(v, lo, hi):  # 0 at lo, 1 at hi
    if hi == lo: return 1.0
    return max(0.0, min(1.0, (v - lo) / (hi - lo)))

stat = {}
for i in range(n):
    p = co[i]; y = abs(p.y); z = p.z; sg = "L" if p.y >= 0 else "R"
    if i in skirtV:
        add("DEF-pelvis", i, 1.0); key = "skirt"
    elif z > 0.68 and y > 0.155:          # 手臂
        t = y
        if t < 0.20:   w = ramp(t, 0.155, 0.20); add("DEF-upper_arm."+sg, i, w); add("DEF-shoulder."+sg, i, 1-w)
        elif t < 0.278 - BLEND/2: add("DEF-upper_arm."+sg, i, 1.0)
        elif t < 0.278 + BLEND/2:
            w = ramp(t, 0.278 - BLEND/2, 0.278 + BLEND/2); add("DEF-forearm."+sg, i, w); add("DEF-upper_arm."+sg, i, 1-w)
        elif t < 0.345: add("DEF-forearm."+sg, i, 1.0)
        elif t < 0.370: w = ramp(t, 0.345, 0.370); add("DEF-hand."+sg, i, w); add("DEF-forearm."+sg, i, 1-w)
        else: add("DEF-hand."+sg, i, 1.0)
        key = "arm"
    elif z <= 0.42 and math.hypot(p.y - (0.05 if p.y >= 0 else -0.05), p.x - 0.01) < 0.10:  # 腿
        if z > 0.26: add("DEF-thigh."+sg, i, 1.0)
        elif z > 0.22: w = ramp(z, 0.26, 0.22); add("DEF-thigh."+sg, i, w); add("DEF-shin."+sg, i, 1-w)
        elif z > 0.09: add("DEF-shin."+sg, i, 1.0)
        elif z > 0.065: w = ramp(z, 0.09, 0.065); add("DEF-shin."+sg, i, w); add("DEF-foot."+sg, i, 1-w)
        else: add("DEF-foot."+sg, i, 1.0)
        key = "leg"
    elif z > 0.79: add("DEF-head", i, 1.0); key = "head"
    elif z > 0.74: 
        w = ramp(z, 0.74, 0.77); add("DEF-neck", i, w); add("DEF-chest", i, 1-w); key = "neck"
    else:
        if z > 0.63: w = ramp(z, 0.63, 0.66); add("DEF-chest", i, w); add("DEF-spine", i, 1-w)
        elif z > 0.52: w = ramp(z, 0.52, 0.55); add("DEF-spine", i, w); add("DEF-pelvis", i, 1-w)
        else: add("DEF-pelvis", i, 1.0)
        key = "torso"
    stat[key] = stat.get(key, 0) + 1
print("REGION", stat)

# ---- 渲染 ----
sc = bpy.context.scene
cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd); sc.collection.objects.link(cam)
cam.location = Vector((2.2, 0, 0.52)); cam.rotation_euler = (math.radians(90), 0, math.radians(90))
cd.type = "ORTHO"; cd.ortho_scale = 1.05
sc.camera = cam; sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading; sh.light = "STUDIO"; sh.color_type = "SINGLE"
sh.single_color = (0.72, 0.74, 0.78); sh.show_shadows = False
sh.show_cavity = True; sh.cavity_type = "BOTH"; sh.curvature_ridge_factor = 1.4; sh.curvature_valley_factor = 1.4
sc.render.resolution_x = 640; sc.render.resolution_y = 900
sc.world = bpy.data.worlds.new("W"); sc.world.color = (0.93, 0.93, 0.95)

def pose(kind):
    for pb in ao.pose.bones: pb.matrix_basis = Matrix.Identity(4)
    def rot(nm, deg, axis):
        pb = ao.pose.bones.get(nm)
        if not pb: return
        Mw = ao.matrix_world @ pb.matrix; hw = Mw.to_translation()
        R = Matrix.Rotation(math.radians(deg), 4, Vector(axis))
        pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(hw) @ R @ Matrix.Translation(-hw) @ Mw)
    if kind == "A45":
        rot("DEF-upper_arm.L", -45, (1, 0, 0)); rot("DEF-upper_arm.R", 45, (1, 0, 0))
    elif kind == "UP30":
        rot("DEF-upper_arm.L", 30, (1, 0, 0)); rot("DEF-upper_arm.R", -30, (1, 0, 0))
    elif kind == "FWD30":
        rot("DEF-upper_arm.L", -30, (0, 0, 1)); rot("DEF-upper_arm.R", 30, (0, 0, 1))
    elif kind == "ELB90":
        rot("DEF-forearm.L", -90, (1, 0, 0)); rot("DEF-forearm.R", 90, (1, 0, 0))
    bpy.context.view_layer.update()

def evl():
    return _evald(o)   # 唯一实现：core/eval.py
EDG = [(e.vertices[0], e.vertices[1]) for e in me.edges]
pose("T"); V0 = evl()
L0 = [ (V0[i]-V0[j]).length for i,j in EDG ]
for k in (os.environ.get("POSES","T,A45,UP30,FWD30,ELB90")).split(","):
    pose(k); sc.render.filepath = "%s/full_%s.png" % (outd, k)
    bpy.ops.render.render(write_still=True); print("R", k)
    V = evl()
    rs = sorted(abs((V[i]-V[j]).length / L0[t] - 1) for t,(i,j) in enumerate(EDG) if L0[t] > 1e-6)
    arm = sorted(abs((V[i]-V[j]).length / L0[t] - 1) for t,(i,j) in enumerate(EDG) if L0[t] > 1e-6 and abs(co[i].y) > 0.18)
    badE = [(i, j) for t,(i,j) in enumerate(EDG) if L0[t] > 1e-6 and abs(co[i].y) > 0.18
            and abs((V[i]-V[j]).length / L0[t] - 1) > 0.20]
    bad = len(badE)
    if bad and k.startswith("ELB"):
        ys = [abs(co[i].y) for i, _ in badE]; zs = [co[i].z for i, _ in badE]
        print("   BADZONE |y| %.3f-%.3f  z %.3f-%.3f  rest_len med=%.4f" % (
            min(ys), max(ys), min(zs), max(zs),
            sorted(L0[t] for t,(i,j) in enumerate(EDG) if (i,j) in set(badE))[len(badE)//2]))
    print("STRETCH %-6s all max=%.2f p99=%.3f | arm n=%d max=%.2f p99=%.3f bad>20%%=%d(%.1f%%)" % (
        k, rs[-1], rs[int(len(rs)*0.99)], len(arm), arm[-1], arm[int(len(arm)*0.99)], bad, 100.0*bad/len(arm)))
bpy.ops.export_scene.gltf(filepath=outd + "/v8_full_T.glb", export_format="GLB", use_selection=False, export_animations=False)
print("OUT", outd + "/v8_full_T.glb")
