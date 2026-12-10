"""把指定岛「并回裙子」：权重按最近裙顶点做 NN 传递，同时删垃圾对象。

用途：岛#144（内衬裙，176 顶点）被 AI 错绑到 thumb.01.R，抬臂/垂手都把内衬拖离裙子。
把它改成「最近裙顶点的同一套权重」，让它跟裙同动。

用法：blender -b -P _rigcheck/skirt_rebind_island.py -- <glb> <zcap> <out.glb> [N=176] [DELJUNK=1]
"""
import bpy, sys, math, bmesh
from collections import Counter
from mathutils import Vector
from mathutils.kdtree import KDTree

argv = sys.argv[sys.argv.index("--") + 1:]
glb, zcap, outg = argv[0], float(argv[1]), argv[2]
def arg(k, d):
    for a in argv:
        if a.startswith(k + "="):
            return type(d)(a.split("=", 1)[1])
    return d
NV = arg("N", 176)
DELJUNK = arg("DELJUNK", 1)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
if DELJUNK:
    for o in list(bpy.data.objects):
        if o.type == "MESH" and len(o.data.vertices) < 100:
            print("DELJUNK", o.name, len(o.data.vertices))
            bpy.data.objects.remove(o, do_unlink=True)
body = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = body.data; mw = body.matrix_world; n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
gn = {g.index: g.name for g in body.vertex_groups}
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
                if nf.index not in seen: seen.add(nf.index); st.append(nf); fs.append(nf.index)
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
skirtV = sorted(cand[0][1]); skirtS = set(skirtV)
print("SKIRT n=%d" % len(skirtV))

# 目标岛：顶点数最接近 NV 且 z 落在裙区的岛
tgt = min((vs for vs in isl if abs(len(vs) - NV) <= 6 and min(co[i].z for i in vs) > 0.40
           and max(co[i].z for i in vs) < 0.60 and vs[0] not in skirtS),
          key=lambda vs: abs(len(vs) - NV), default=None)
if tgt is None:
    print("NO_TARGET"); sys.exit(1)
c0 = sum((co[i] for i in tgt), Vector()) / len(tgt)
print("TARGET n=%d centroid(%+.3f,%+.3f,%.3f) top=%s" %
      (len(tgt), c0.x, c0.y, c0.z, Counter(top1[i] for i in tgt).most_common(2)))

kd = KDTree(len(skirtV))
for k, i in enumerate(skirtV): kd.insert(co[i], k)
kd.balance()

gi = {g.name: g for g in body.vertex_groups}
moved = 0; dsum = 0.0
for i in tgt:
    _, k, d = kd.find(co[i])
    src = skirtV[k]; dsum += d; moved += 1
    w = [(gn[g.group], g.weight) for g in me.vertices[src].groups]
    for g in list(me.vertices[i].groups):
        body.vertex_groups[g.group].remove([i])
    for nm, wt in w:
        if nm in gi: gi[nm].add([i], wt, "REPLACE")
print("REBIND %d verts  avg NN dist %.1fmm" % (moved, dsum / max(moved, 1) * 1000))
bpy.ops.export_scene.gltf(filepath=outg, export_format="GLB", use_selection=False, export_animations=True)
print("OUT", outg)
