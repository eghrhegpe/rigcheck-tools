"""DEPRECATED 2026-12-21 —— 旧 part-first 绑骨，已被 rig_parts2.py（+ core/parts 插件）替代。
仅留作审计对照，不得作为建骨/绑骨入口（通用建骨入口见 run.py skelbuild 与 tools/rig/STANDARD.md）。

原说明：部位化绑骨（part-first）：每个部位一个独立工具，先认领顶点、只在该部位的骨链内分权重，
最后跑 leak 审计，禁止跨部位权重（Tripo 那种「骨架黏在头发/裙子上」就是缺这一步）。

用法: blender -b -P _rigcheck/rig_parts.py -- <v8.obj> <out.glb>
"""
import tempfile
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, math, bmesh
from core.rig import new_bone  # noqa: E402
from mathutils import Vector, Matrix

a = sys.argv[sys.argv.index("--") + 1:]
src, outg = a[0], a[1]
bpy.ops.wm.read_factory_settings(use_empty=True)
if src.lower().endswith(".obj"): bpy.ops.wm.obj_import(filepath=src)
else: bpy.ops.import_scene.gltf(filepath=src)
o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
me = o.data; MW = o.matrix_world
bm = bmesh.new(); bm.from_mesh(me)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
bm.to_mesh(me); bm.free(); me.update()
co = [MW @ v.co for v in me.vertices]; n = len(co)
cx = sum(c.x for c in co)/n; cy = sum(c.y for c in co)/n
H = max(c.z for c in co) - min(c.z for c in co)
LR = "Y"                     # 由肩高带包围盒判定（v8: Y 0.841 > X 0.225）
def Y(p): return p.y

# ---------- 岛 ----------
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
INFO = []
for vs in isl:
    zs = [co[i].z for i in vs]; ys = [co[i].y for i in vs]
    INFO.append(dict(vs=vs, n=len(vs), z0=min(zs), z1=max(zs),
                     rm=max(math.hypot(co[i].x-cx, co[i].y-cy) for i in vs),
                     ay=sum(abs(y) for y in ys)/len(ys)))

# ---------- 部位认领（先到先得）----------
part = {}
def claim(name, verts):
    k = 0
    for i in verts:
        if i not in part: part[i] = name; k += 1
    return k

# 1) 裙：同高度带、外径够、成规模
skirtV = set()
for it in INFO:
    if it["n"] >= 300 and it["z0"] > 0.42 and it["z1"] < 0.68 and it["rm"] >= 0.12:
        skirtV |= set(it["vs"])
claim("skirt", skirtV)
# 2) 头发：整岛从头顶垂到髋以上，或 z>0.88 的顶发
hairV = set()
for it in INFO:
    if it["z1"] > 0.78 and it["z0"] < 0.74 and it["ay"] < 0.16 and it["rm"] < 0.18 and it["n"] >= 200:
        hairV |= set(it["vs"])
hairV |= {i for i in range(n) if co[i].z > 0.885 and i not in part}
claim("hair", hairV)
# 3) 手臂（沿 ±Y 展开的薄壳）
for s, sg in (("L", 1), ("R", -1)):
    armV = [i for i in range(n) if i not in part and (co[i].y*sg) > 0.085 and 0.68 < co[i].z < 0.86]
    claim("arm"+s, armV)
# 4) 腿
nearest = {}
for i in range(n):
    if i in part or co[i].z > 0.47: continue
    dL = math.hypot(co[i].y - 0.05, co[i].x - 0.01)
    dR = math.hypot(co[i].y + 0.05, co[i].x - 0.01)
    if min(dL, dR) < 0.11: nearest[i] = "L" if dL <= dR else "R"
claim("legL", [i for i, s_ in nearest.items() if s_ == "L"])
claim("legR", [i for i, s_ in nearest.items() if s_ == "R"])
# 5) 头 / 颈 / 躯干
claim("head", [i for i in range(n) if i not in part and co[i].z > 0.79])
claim("neck", [i for i in range(n) if i not in part and co[i].z > 0.74 and abs(co[i].y) < 0.07])
claim("torso", [i for i in range(n) if i not in part])

# ---------- 骨 ----------
ALLOW = {
 "pelvis": ["DEF-pelvis"], "spine": ["DEF-spine"], "chest": ["DEF-chest"],
 "neck": ["DEF-neck"], "head": ["DEF-head"],
}
ad = bpy.data.armatures.new("PARTS"); ao = bpy.data.objects.new("PARTS", ad)
bpy.context.scene.collection.objects.link(ao); bpy.context.view_layer.objects.active = ao
bpy.ops.object.mode_set(mode="EDIT")
eb = ad.edit_bones

Z = lambda z: (0, 0, z)
pel = new_bone(eb, "DEF-pelvis", Z(0.42), Z(0.52))
sp  = new_bone(eb, "DEF-spine", Z(0.52), Z(0.63), pel)
ch  = new_bone(eb, "DEF-chest", Z(0.63), Z(0.74), sp)
nk  = new_bone(eb, "DEF-neck", Z(0.74), Z(0.79), ch)
hd  = new_bone(eb, "DEF-head", Z(0.79), Z(0.95), nk)
hb  = new_bone(eb, "DEF-hair", (0.03, 0, 0.86), (-0.06, 0, 0.62), hd)
hs = {}
for s, sg in (("L", 1), ("R", -1)):
    hs[s] = new_bone(eb, "DEF-hair."+s, (0.02, sg*0.07, 0.84), (0.02, sg*0.10, 0.60), hd)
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
G = {b.name: o.vertex_groups.new(name=b.name) for b in ad.bones}
def w(nm, i, val):
    if val > 1e-4: G[nm].add([i], min(1.0, val), "REPLACE")
def ramp(v, lo, hi): return max(0.0, min(1.0, (v-lo)/(hi-lo))) if hi != lo else 1.0

for i, pt in part.items():
    p = co[i]; z = p.z; s = pt[-1] if pt[-1] in "LR" else ("L" if p.y >= 0 else "R"); t = abs(p.y)
    if pt == "skirt": w("DEF-skirt", i, 1.0)
    elif pt == "hair":
        if z > 0.86: w("DEF-hair", i, 1.0)
        else:
            k = ramp(z, 0.86, 0.62); w("DEF-hair", i, 1-k); w("DEF-hair."+s, i, k)
    elif pt.startswith("arm"):
        if t < 0.12: k = ramp(t, 0.085, 0.12); w("DEF-shoulder."+s, i, k); w("DEF-chest", i, 1-k)
        elif t < 0.20: k = ramp(t, 0.12, 0.20); w("DEF-upper_arm."+s, i, k); w("DEF-shoulder."+s, i, 1-k)
        elif t < 0.275: w("DEF-upper_arm."+s, i, 1.0)
        elif t < 0.281: k = ramp(t, 0.275, 0.281); w("DEF-forearm."+s, i, k); w("DEF-upper_arm."+s, i, 1-k)
        elif t < 0.350: w("DEF-forearm."+s, i, 1.0)
        elif t < 0.358: k = ramp(t, 0.350, 0.358); w("DEF-hand."+s, i, k); w("DEF-forearm."+s, i, 1-k)
        else: w("DEF-hand."+s, i, 1.0)
    elif pt.startswith("leg"):
        if z > 0.42:
            k = ramp(z, 0.47, 0.42); w("DEF-thigh."+s, i, k); w("DEF-pelvis", i, 1-k)
        elif z > 0.26: w("DEF-thigh."+s, i, 1.0)
        elif z > 0.22: k = ramp(z, 0.26, 0.22); w("DEF-thigh."+s, i, k); w("DEF-shin."+s, i, 1-k)
        elif z > 0.09: w("DEF-shin."+s, i, 1.0)
        elif z > 0.065: k = ramp(z, 0.09, 0.065); w("DEF-shin."+s, i, k); w("DEF-foot."+s, i, 1-k)
        else: w("DEF-foot."+s, i, 1.0)
    elif pt == "head": w("DEF-head", i, 1.0)
    elif pt == "neck":
        k = ramp(z, 0.74, 0.77); w("DEF-neck", i, k); w("DEF-chest", i, 1-k)
    else:
        if z > 0.63: k = ramp(z, 0.63, 0.66); w("DEF-chest", i, k); w("DEF-spine", i, 1-k)
        elif z > 0.52: k = ramp(z, 0.52, 0.55); w("DEF-spine", i, k); w("DEF-pelvis", i, 1-k)
        else: w("DEF-pelvis", i, 1.0)

# ---------- 跨部位泄漏审计 ----------
ALLOWED = {
 "skirt": {"DEF-skirt"}, "hair": {"DEF-hair", "DEF-hair.L", "DEF-hair.R"},
 "head": {"DEF-head"}, "neck": {"DEF-neck", "DEF-chest"},
 "torso": {"DEF-pelvis", "DEF-spine", "DEF-chest"},
 "armL": {"DEF-shoulder.L", "DEF-upper_arm.L", "DEF-forearm.L", "DEF-hand.L", "DEF-chest"},
 "armR": {"DEF-shoulder.R", "DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R", "DEF-chest"},
 "legL": {"DEF-thigh.L", "DEF-shin.L", "DEF-foot.L", "DEF-pelvis"},
 "legR": {"DEF-thigh.R", "DEF-shin.R", "DEF-foot.R", "DEF-pelvis"},
}
gname = {g.index: g.name for g in o.vertex_groups}
leak = {}
for i, pt in part.items():
    for ge in me.vertices[i].groups:
        if ge.weight <= 1e-4: continue
        nm = gname[ge.group]
        if nm not in ALLOWED[pt]:
            leak.setdefault((pt, nm), 0); leak[(pt, nm)] += 1
from collections import Counter
cnt = Counter(part.values())
print("PARTCOUNTS", dict(cnt))
print("LEAK_TOTAL", sum(leak.values()))
for k, v in sorted(leak.items(), key=lambda x: -x[1])[:10]: print("  LEAK", k, v)

# ---------- 部位着色渲染 ----------
COL = {"skirt": (0.85,0.25,0.20,1), "hair": (0.55,0.35,0.75,1), "head": (0.90,0.75,0.45,1),
       "neck": (0.95,0.85,0.60,1), "torso": (0.45,0.60,0.85,1),
       "armL": (0.30,0.75,0.55,1), "armR": (0.25,0.55,0.40,1),
       "legL": (0.80,0.80,0.30,1), "legR": (0.60,0.60,0.20,1)}
me.materials.clear(); midx = {}
for k,(nm,c) in enumerate(COL.items()):
    m = bpy.data.materials.new(nm); m.use_nodes = True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = c
    m.diffuse_color = c; me.materials.append(m); midx[nm] = k
for pol in me.polygons:
    cnt2 = Counter(part.get(v, "torso") for v in pol.vertices)
    pol.material_index = midx[cnt2.most_common(1)[0][0]]
sc = bpy.context.scene
cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd); sc.collection.objects.link(cam)
cd.type = "ORTHO"; cd.ortho_scale = 1.05; sc.camera = cam
sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading; sh.light = "STUDIO"; sh.color_type = "MATERIAL"; sh.show_shadows = False
sh.show_cavity = True; sh.cavity_type = "BOTH"
sc.render.resolution_x = 620; sc.render.resolution_y = 880
sc.world = bpy.data.worlds.new("W"); sc.world.color = (0.95,0.95,0.97)
import os
od = os.environ.get("PARTOUT", os.path.join(tempfile.gettempdir(), "rvp"))
for nm, loc, rot in (("front", (2.4,0,0.52), (math.radians(90),0,math.radians(90))),
                     ("side", (0,2.4,0.52), (math.radians(90),0,math.radians(180)))):
    cam.location = Vector(loc); cam.rotation_euler = rot
    sc.render.filepath = od + "/parts_%s.png" % nm
    bpy.ops.render.render(write_still=True); print("R", nm)

bpy.ops.export_scene.gltf(filepath=outg, export_format="GLB", use_selection=False, export_animations=False)
print("OUT", outg)
