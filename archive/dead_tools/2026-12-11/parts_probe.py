"""认领探针：把 parts/ 的认领链（原样、零改动）跑到任意一个未绑网格上，
不看权重、不建骨，只回答三件事 —— 谁被认领了、岛有没有被切碎、两条高危带有多脏。

用法: blender -b -P _rigcheck/parts_probe.py -- <mesh.obj|glb|fbx> <tag> <outdir>
产出: <outdir>/probe_<tag>.png（部位着色 front/side 两视）+ 一行 JSON 到 stdout（前缀 JSON_）
"""
import bpy, sys, os, math, json, bmesh
from collections import Counter
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts
from parts.reframe import fit

a = sys.argv[sys.argv.index("--") + 1:]
src, tag, od = a[0], a[1], a[2]
os.makedirs(od, exist_ok=True)

bpy.ops.wm.read_factory_settings(use_empty=True)
if src.lower().endswith(".obj"): bpy.ops.wm.obj_import(filepath=src)
elif src.lower().endswith(".fbx"): bpy.ops.import_scene.fbx(filepath=src)
else: bpy.ops.import_scene.gltf(filepath=src)
o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
me = o.data; MW = o.matrix_world
bm = bmesh.new(); bm.from_mesh(me); bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5); bm.to_mesh(me); bm.free(); me.update()
co = [MW @ v.co for v in me.vertices]; n = len(co)
cx = sum(c.x for c in co)/n; cy = sum(c.y for c in co)/n
H = max(c.z for c in co) - min(c.z for c in co)
zs = [c.z for c in co]

bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen = set(); isl = []
for f in bm.faces:
    if f.index in seen: continue
    st=[f]; seen.add(f.index); vs=set()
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
    zz=[co[i].z for i in vs]; yy=[co[i].y for i in vs]
    INFO.append(dict(vs=vs, n=len(vs), z0=min(zz), z1=max(zz),
                     rm=max(math.hypot(co[i].x-cx, co[i].y-cy) for i in vs),
                     ay=sum(abs(y) for y in yy)/len(yy)))
ramp = lambda v, lo, hi: max(0.0, min(1.0, (v-lo)/(hi-lo))) if hi != lo else 1.0
ctx = dict(co=co, n=n, cx=cx, cy=cy, H=H, isl=INFO, ramp=ramp)
REF = fit(co, n)
ctx["ref"] = REF
ctx["isl_of"] = {v: k for k, it in enumerate(INFO) for v in it["vs"]}
ADJ = {}
for e in me.edges:
    a_, b_ = e.vertices
    ADJ.setdefault(a_, []).append(b_)
    ADJ.setdefault(b_, []).append(a_)
ctx["adj"] = ADJ
print("ADJ edges=%d avgdeg=%.2f" % (len(me.edges), 2.0 * len(me.edges) / max(1, n)))
print("REF hip=%.3f hem=%.3f rshin=%.4f yL=%.3f yR=%.3f arm=%.3f" % (REF.z_hip, REF.z_hem, REF.r_shin, REF.yL, REF.yR, REF.y_arm_max))

taken=set(); part={}; owner={}
for P in parts.PARTS:
    p_ = P(); got = p_.claim(ctx, taken)
    for i, sub in got.items():
        if i in taken: continue
        part[i]=sub; owner[i]=p_.name; taken.add(i)

cnt = Counter(owner.values())
# 岛纯度：一个岛里出现 ≥2 个部位 = 认领边界切穿了连通面
mixed = 0; mixed_n = 0
for vs in isl:
    ps = Counter(owner.get(i) for i in vs)
    if len([k for k in ps if k]) >= 2: mixed += 1; mixed_n += len(vs)
# 每部位的岛数与最大岛占比
frag = {}
for nm in cnt:
    sizes = sorted([sum(1 for i in vs if owner.get(i)==nm) for vs in isl], reverse=True)
    sizes = [s for s in sizes if s]
    frag[nm] = dict(islands=len(sizes), top_share=round(sizes[0]/cnt[nm], 3) if sizes else 0)
# 高危带一：头发垂进腿/髋区间（z<0.60）
hair = [i for i in part if owner[i]=="hair"]
hair_low = [i for i in hair if co[i].z < REF.z_hip - 0.02 * H]
# 高危带二：裙顶点落进腿柱（离腿轴 < 0.11）
skirt = [i for i in part if owner[i]=="skirt"]
def legdist(i):
    p = co[i]; return min(REF.dleg(p))
skirt_in_leg = [i for i in skirt if legdist(i) < REF.r_leg(co[i].z)]
arm = {s: [i for i in part if owner[i]=="arm" and part[i]=="arm"+s] for s in "LR"}
leg = {s: [i for i in part if owner[i]=="leg" and part[i]=="leg"+s] for s in "LR"}
res = dict(tag=tag, n=n, hip=round(REF.z_hip,3), hem=round(REF.z_hem,3), H=round(H,3), islands=len(isl),
           span_y=round(max(c.y for c in co)-min(c.y for c in co),3),
           counts=dict(cnt),
           mixed_islands=mixed, mixed_verts=mixed_n,
           frag=frag,
           hair=dict(n=len(hair), low60=len(hair_low), low_share=round(len(hair_low)/max(1,len(hair)),3),
                     z0=round(min([co[i].z for i in hair]),3) if hair else None),
           skirt=dict(n=len(skirt), in_leg=len(skirt_in_leg),
                      in_leg_share=round(len(skirt_in_leg)/max(1,len(skirt)),3),
                      z0=round(min([co[i].z for i in skirt]),3) if skirt else None,
                      z1=round(max([co[i].z for i in skirt]),3) if skirt else None),
           arm=dict(L=len(arm["L"]), R=len(arm["R"]),
                    ymax=round(max([abs(co[i].y) for i in arm["L"]+arm["R"]] or [0]),3),
                    z0=round(min([co[i].z for i in arm["L"]+arm["R"]] or [0]),3),
                    z1=round(max([co[i].z for i in arm["L"]+arm["R"]] or [0]),3)),
           leg=dict(L=len(leg["L"]), R=len(leg["R"])))

# ---- 部位着色渲染 ----
COL = {"skirt": (0.85,0.25,0.20,1), "hair": (0.55,0.35,0.75,1), "head": (0.90,0.75,0.45,1),
       "neck": (0.95,0.85,0.60,1), "torso": (0.45,0.60,0.85,1),
       "armL": (0.20,0.70,0.50,1), "armR": (0.20,0.55,0.40,1),
       "legL": (0.80,0.80,0.30,1), "legR": (0.60,0.60,0.20,1)}
me.materials.clear(); midx={}
for nm,c in COL.items():
    m = bpy.data.materials.new(nm); m.use_nodes=True
    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = c
    m.diffuse_color = c; me.materials.append(m); midx[nm]=len(midx)
for pol in me.polygons:
    cc = Counter(part.get(v,"torso") for v in pol.vertices)
    pol.material_index = midx[cc.most_common(1)[0][0]]
sc = bpy.context.scene
cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd); sc.collection.objects.link(cam)
cd.type="ORTHO"; cd.ortho_scale=1.08; sc.camera=cam
sc.render.engine="BLENDER_WORKBENCH"
sh=sc.display.shading; sh.light="STUDIO"; sh.color_type="MATERIAL"; sh.show_shadows=False
sh.show_cavity=True; sh.cavity_type="BOTH"
sc.render.resolution_x=520; sc.render.resolution_y=760
sc.world=bpy.data.worlds.new("W"); sc.world.color=(0.96,0.96,0.97)
zc = (max(zs)+min(zs))/2
for vn, loc, rot in (("front",(2.4,0,zc),(math.radians(90),0,math.radians(90))),
                     ("side",(0,2.4,zc),(math.radians(90),0,math.radians(180)))):
    cam.location=Vector(loc); cam.rotation_euler=rot
    sc.render.filepath = os.path.join(od, "probe_%s_%s.png" % (tag, vn))
    bpy.ops.render.render(write_still=True)
res["png"] = [os.path.join(od,"probe_%s_%s.png"%(tag,v)) for v in ("front","side")]
print("JSON_" + json.dumps(res, ensure_ascii=False))
