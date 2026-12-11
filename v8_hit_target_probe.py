"""v8 命中目标探针：把 525 个命中的「目标面」按连通岛归类，判是裙片互穿还是插进身体。"""
import bpy, sys, math, bmesh
from collections import Counter
from mathutils import Vector
from mathutils.bvhtree import BVHTree
a = sys.argv[sys.argv.index("--") + 1:]
src = a[0]; ZCAP = 0.68
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
me = o.data; mw = o.matrix_world; co = [mw @ v.co for v in me.vertices]; n = len(co)
cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen = set(); isl = []; face2isl = {}
for f in bm.faces:
    if f.index in seen: continue
    st = [f]; seen.add(f.index); fs = [f.index]
    while st:
        c = st.pop()
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen: seen.add(nf.index); st.append(nf); fs.append(nf.index)
    k = len(isl); isl.append(sorted({vi for fi in fs for vi in me.polygons[fi].vertices}))
    for fi in fs: face2isl[fi] = k
bm.free()
rmax = [max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs) for vs in isl]
zr = [(min(co[i].z for i in vs), max(co[i].z for i in vs)) for vs in isl]
grp = [k for k in range(len(isl)) if len(isl[k]) >= 300 and zr[k][0] > 0.38 and zr[k][1] <= ZCAP and rmax[k] >= 0.12]
skirtV = {i for k in grp for i in isl[k]}; skirtI = set(grp)
bodyF = [p for p in me.polygons if face2isl[p.index] not in skirtI]
bvh = BVHTree.FromPolygons([c.copy() for c in co], [list(p.vertices) for p in bodyF], all_triangles=False)
tv = []; tf = []
def snap(tw):
    for e in tw:
        if e[0] != -1: return e
    return -1
hit = []
for vi in skirtV:
    p = co[vi]
    st = 1e9
    for s in (0.002, 0.02, 0.05):
        loc, nor, idx, d = bvh.find_nearest(p, s * 3)
        if loc is not None: st = d; break
    if st <= 0.03:
        fk = face2isl[bodyF[idx].index]
        hit.append((vi, st * 1000, fk))
print("SKIRT islands=%s verts=%d  HIT=%d" % (sorted(grp), len(skirtV), len(hit)))
cnt = Counter(fk for _, _, fk in hit)
print("\n按目标岛：")
for fk, c in cnt.most_common(10):
    z0, z1 = zr[fk]; ds = [d for _, d, f in hit if f == fk]
    print("  岛#%-4d 顶点%-5d z %.2f-%.2f rmax %.3f  命中%4d  最深%5.1fmm  均%4.1f" %
          (fk, len(isl[fk]), z0, z1, rmax[fk], c, max(ds), sum(ds) / len(ds)))
