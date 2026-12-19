"""裙摆物理探针：把裙壳挂成布料、身体做碰撞体，跑 60 帧，逐帧量穿透。

用途：几何量出来的「穿透 mm」到底算不算隐患，由物理给答案。
- 布料解算后自己弹开 → 引擎侧有兜底，属可容忍本底；
- 布料解算后仍然穿 / 炸开 / 抖动 → 建模级缺陷，无法靠运行时掩盖。

用法：blender -b -P _rigcheck/skirt_phys_probe.py -- <glb> <zcap> <outdir> [TAG=x] [FRAMES=60] [PINZ=0.02]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, math, os, bmesh
from collections import Counter
from mathutils import Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
glb, zcap, outd = argv[0], float(argv[1]), argv[2]
def arg(k, d):
    import os as _o, sys as _s
    from core.cli import opt
    return opt(argv, k, d, eq=True)
TAG = arg("TAG", "x")
FRAMES = arg("FRAMES", 60)
PINZ = arg("PINZ", 0.02)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = body.data; mw = body.matrix_world
gn = {g.index: g.name for g in body.vertex_groups}
n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
top1 = [None] * n
for v in me.vertices:
    gs = list(v.groups)
    if gs: top1[v.index] = gn[max(gs, key=lambda g: g.weight).group]

bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen = set(); isl = []
for f in bm.faces:
    if f.index in seen: continue
    st = [f]; seen.add(f.index); fs = [f.index]
    while st:
        c = st.pop()
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen:
                    seen.add(nf.index); st.append(nf); fs.append(nf.index)
    isl.append(sorted({vi for fi in fs for vi in me.polygons[fi].vertices}))
bm.free()
ACC = ("DEF-pelvis", "DEF-thigh", "DEF-spine")
cand = []
for vs in isl:
    if len(vs) < 200: continue
    zs = [co[i].z for i in vs]
    if min(zs) < 0.25 or max(zs) > zcap or (max(zs) - min(zs)) < 0.10: continue
    if max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs) < 0.115: continue
    b = len({int((math.atan2(co[i].y - cy, co[i].x - cx) + math.pi) / (2 * math.pi) * 36) % 36 for i in vs})
    if b < 18: continue
    if Counter((top1[i] or "-").split(".")[0] for i in vs).most_common(1)[0][0] not in ACC: continue
    cand.append((len(vs), vs))
cand.sort(key=lambda t: -t[0])
skirtV = set(cand[0][1])
z0 = min(co[i].z for i in skirtV); z1 = max(co[i].z for i in skirtV)
print("SKIRT %s n=%d z %.3f-%.3f" % (TAG, len(skirtV), z0, z1))

# ---------- 身体（去掉裙岛面）----------
Vb = []; Tb = []
bmap = {}
for v in me.vertices:
    if v.index in skirtV: continue
    bmap[v.index] = len(Vb); Vb.append(co[v.index][:])
for p in me.polygons:
    if all(i in skirtV for i in p.vertices): continue
    idx = [bmap[i] for i in p.vertices if i in bmap]
    for k in range(1, len(idx) - 1): Tb.append((idx[0], idx[k], idx[k + 1]))
print("BODY tris=%d" % len(Tb))

bd = bpy.data.meshes.new("BODYM")
bd.from_pydata(Vb, [], Tb); bd.update()
bob = bpy.data.objects.new("BODYCOL", bd); bpy.context.scene.collection.objects.link(bob)
bob.modifiers.new("Coll", "COLLISION")
bob.collision.thickness_outer = 0.002
bob.collision.thickness_inner = 0.002
bob.collision.cloth_friction = 15.0

# ---------- 裙岛 → 布料 ----------
sv = sorted(skirtV); smap = {i: k for k, i in enumerate(sv)}
Vs = [co[i][:] for i in sv]; Ts = []
for p in me.polygons:
    if all(i in skirtV for i in p.vertices):
        idx = [smap[i] for i in p.vertices]
        for k in range(1, len(idx) - 1): Ts.append((idx[0], idx[k], idx[k + 1]))
sd = bpy.data.meshes.new("SKIRTM"); sd.from_pydata(Vs, [], Ts); sd.update()
sob = bpy.data.objects.new("SKIRTCLOTH", sd); bpy.context.scene.collection.objects.link(sob)
pin = sob.vertex_groups.new(name="PIN")
pin.add([k for k, i in enumerate(sv) if co[i].z > z1 - PINZ - 0.004], 1.0, "REPLACE")
cl = sob.modifiers.new("Cloth", "CLOTH").settings
cl.vertex_group_mass = "PIN"
cl.quality = 8
cl.mass = 0.25
cl.tension_stiffness = 20.0
cl.compression_stiffness = 20.0
cl.shear_stiffness = 10.0
cl.bending_stiffness = 1.0
cl.air_damping = 2.0
cl.use_pressure = False

scn = bpy.context.scene
scn.frame_start = 1; scn.frame_end = FRAMES + 2
bpy.context.view_layer.objects.active = sob
scn.frame_set(1)

bvh = BVHTree.FromPolygons(Vb, Tb, all_triangles=True)
rows = []
base = None
for f in range(1, FRAMES + 1):
    scn.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = sob.evaluated_get(dg)
    m = ev.to_mesh()
    pts = [ev.matrix_world @ v.co for v in m.vertices]
    hits = 0; dmax = 0.0
    for k, p in enumerate(pts):
        loc, nor, idx, _ = bvh.find_nearest(p)
        if loc is None: continue
        s = (p - loc).dot(nor)
        if s < -1e-4:
            hits += 1; dmax = max(dmax, -s)
    disp = max((pts[k] - Vector(Vs[k])).length for k in range(len(pts)))
    ev.to_mesh_clear()
    rows.append((f, hits, dmax * 1000, disp * 1000))
    if f <= 3 or f % 10 == 0:
        print("F%03d 穿透 %3d  最深 %5.1fmm  位移 %5.1fmm" % (f, hits, dmax * 1000, disp * 1000))

print("\n[PHYS %s] 帧  穿透顶点  最深mm  最大位移mm" % TAG)
for r in rows:
    if r[0] in (1, 2, 5, 10, 20, 30, 45, 60) or r[0] == FRAMES:
        print("  %3d  %5d  %6.1f  %8.1f" % r)
with open(os.path.join(outd, "phys_%s.txt" % TAG), "w", encoding="utf-8") as _wf_out:
    _wf_out.write("\n".join("%d,%d,%.2f,%.2f" % r for r in rows) + "\n")
print("PHYSCSV", os.path.join(outd, "phys_%s.txt" % TAG))
