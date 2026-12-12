"""碰撞目标审计：那 91 个 `forearm.R` 面到底是什么——碎片？皮肤？还是裙褶？

做法（不依赖材质分区）：
1. 把命中的目标面按连通岛归类，逐岛打印规模/包围盒/权重骨/到手臂骨的距离；
2. 每岛做射线测试：从质心向 ±Y/±Z/径向打 6 条，看先撞到「裙主岛」还是「身体」，判断它在裙内还是裙外；
3. 可选导出：只留这些岛 + 裙主岛做渲染。

用法：blender -b -P _rigcheck/skirt_hit_audit.py -- <glb> <zcap> <outdir> [TAG=x] [SHOT=0]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import rigcheck_util as ru
from core.geom import seg_dist as dseg
import bpy, sys, math, bmesh, os
from collections import Counter, defaultdict
from mathutils import Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
glb, zcap, outd = argv[0], float(argv[1]), argv[2]
def arg(k, d):
    return ru.cliop(argv, k, d, eq=True)
TAG = arg("TAG", "x"); SHOT = arg("SHOT", 0)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
objs = [o for o in bpy.data.objects if o.type == "MESH"]
print("OBJECTS", [(o.name, len(o.data.vertices)) for o in objs])
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body = max(objs, key=lambda o: len(o.data.vertices))
me = body.data; mw = body.matrix_world; n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
gn = {g.index: g.name for g in body.vertex_groups}
top1 = [None] * n
for v in me.vertices:
    gs = list(v.groups)
    if gs: top1[v.index] = gn[max(gs, key=lambda g: g.weight).group]

bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen = set(); isl = []; isl_of = {}
for f in bm.faces:
    if f.index in seen: continue
    st = [f]; seen.add(f.index); fs = [f.index]
    while st:
        c = st.pop()
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen:
                    seen.add(nf.index); st.append(nf); fs.append(nf.index)
    vs = sorted({vi for fi in fs for vi in me.polygons[fi].vertices})
    k = len(isl); isl.append(vs)
    for v in vs: isl_of[v] = k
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
skirtV = set(cand[0][1]); skirtI = isl_of[next(iter(skirtV))]

# BVH: 全身体（去裙） + 裙
Vb = []; Tb = []; tri2face = []
bmap = {i: k for k, i in enumerate(i for i in range(n) if i not in skirtV)}
Vb = [co[i][:] for i in range(n) if i not in skirtV]
for p in me.polygons:
    if all(i in skirtV for i in p.vertices): continue
    idx = [bmap[i] for i in p.vertices]
    for k in range(1, len(idx) - 1):
        Tb.append((idx[0], idx[k], idx[k + 1])); tri2face.append(p.index)
bvhB = BVHTree.FromPolygons(Vb, Tb, all_triangles=True)
Vs = [co[i][:] for i in sorted(skirtV)]; smap = {i: k for k, i in enumerate(sorted(skirtV))}
Ts = []
for p in me.polygons:
    if all(i in skirtV for i in p.vertices):
        idx = [smap[i] for i in p.vertices]
        for k in range(1, len(idx) - 1): Ts.append((idx[0], idx[k], idx[k + 1]))
bvhS = BVHTree.FromPolygons(Vs, Ts, all_triangles=True)

def build_other(excl):
    V2 = []; T2 = []
    mp = {i: j for j, i in enumerate(i for i in range(n) if i not in skirtV and isl_of[i] != excl)}
    V2 = [co[i][:] for i in range(n) if i not in skirtV and isl_of[i] != excl]
    for p in me.polygons:
        if all(i in skirtV for i in p.vertices): continue
        if isl_of[p.vertices[0]] == excl: continue
        idx = [mp[i] for i in p.vertices]
        for k2 in range(1, len(idx) - 1): T2.append((idx[0], idx[k2], idx[k2 + 1]))
    return BVHTree.FromPolygons(V2, T2, all_triangles=True)
_cache = {}
def bvhOther(k):
    if k not in _cache: _cache[k] = build_other(k)
    return _cache[k]

hits = {}
for i in skirtV:
    loc, nor, fi, _ = bvhB.find_nearest(co[i])
    if loc is None: continue
    s = (co[i] - loc).dot(nor)
    if s < -1e-4: hits[i] = (-s * 1000, tri2face[fi], loc.copy(), nor.copy())
print("HITVERTS", len(hits), "max %.1fmm" % max(v[0] for v in hits.values()))

# 按目标面的岛归类
tg = defaultdict(list)
for i, (d, fp, loc, nor) in hits.items():
    tg[isl_of[me.polygons[fp].vertices[0]]].append((i, d, fp))

fa = None
for b in arm.data.bones:
    if b.name.startswith("DEF-forearm.R"): fa = (mw @ b.head_local, mw @ b.tail_local)
for b in arm.data.bones:
    if b.name.startswith("DEF-hand") or b.name.startswith("DEF-palm"):
        hh = mw @ b.head_local; print("ARMBONE %-16s head(%+.3f,%+.3f,%.3f)" % (b.name, hh.x, hh.y, hh.z))
print("ARMBONE forearm.R head(%+.3f,%+.3f,%.3f) len=%.3f" % (fa[0].x, fa[0].y, fa[0].z, (fa[1]-fa[0]).length))
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))

print("\n=== 目标岛清单（按命中数）===")
rows = []
for k, lst in sorted(tg.items(), key=lambda kv: -len(kv[1])):
    vs = isl[k]
    c = sum((co[v] for v in vs), Vector()) / len(vs)
    zs = [co[v].z for v in vs]
    rs = [math.hypot(co[v].x - cx, co[v].y - cy) for v in vs]
    tg2 = Counter(top1[v] for v in vs).most_common(2)
    darm = dseg(c, *fa) if fa else -1
    # 射线：向 6 个方向打（排除本岛自身，避免自撞）
    out = []
    for dv in (Vector((0, 1, 0)), Vector((0, -1, 0)), Vector((1, 0, 0)), Vector((-1, 0, 0)), Vector((0, 0, 1)), Vector((0, 0, -1))):
        hS = bvhS.ray_cast(c + dv * 1e-4, dv, 1.0)
        hB = bvhOther(k).ray_cast(c + dv * 1e-4, dv, 1.0)
        ds = hS[3] if hS[0] else 9.9
        db = hB[3] if hB[0] else 9.9
        out.append("裙%.0f" % (ds * 1000) if ds < db else ("體%.0f" % (db * 1000) if db < 9 else "空"))
    rows.append((len(lst), k, len(vs), c, min(zs), max(zs), max(rs), tg2, darm, out))
    print("岛#%-4d 顶点%-5d 命中%-4d 质心(%+.3f,%+.3f,%.3f) z%.2f-%.2f rmax%.3f 手臂距%.3f 权%s 射线[%s]" %
          (k, len(vs), len(lst), c.x, c.y, c.z, min(zs), max(zs), max(rs), darm,
           "|".join("%s:%d" % (a, b) for a, b in tg2), " ".join(out)))
print("\nSUMMARY 命中岛数=%d  命中最多的岛顶点=%d  该岛是否=裙主岛:%s" %
      (len(tg), rows[0][2], rows[0][1] == skirtI))

if SHOT:
    keep = {r[1] for r in rows[:6]} | {skirtI}
    ca = me.color_attributes.new(name="aud", type="BYTE_COLOR", domain="CORNER")
    me.color_attributes.active_color = ca
    for p in me.polygons:
        k = isl_of[p.vertices[0]]
        if k == skirtI: c = (0.80, 0.82, 0.88)
        elif k in keep: c = (0.90, 0.15, 0.15)
        else: c = (0.93, 0.92, 0.90)
        for li in p.loop_indices: ca.data[li].color = (c[0], c[1], c[2], 1.0)
    scn = bpy.context.scene
    scn.render.engine = "BLENDER_WORKBENCH"
    scn.display.shading.light = "STUDIO"; scn.display.shading.color_type = "VERTEX"
    scn.render.resolution_x = 760; scn.render.resolution_y = 760
    scn.world = bpy.data.worlds.new("W"); scn.world.color = (1, 1, 1)
    cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd)
    scn.collection.objects.link(cam); scn.camera = cam
    cd.type = "ORTHO"; cd.ortho_scale = 0.34
    tgt = Vector((-0.07, -0.04, 0.52))
    for nm, ang in (("front", -1.4), ("right", -2.7)):
        cam.location = tgt + Vector((3 * math.cos(ang), 3 * math.sin(ang), 0.25))
        cam.rotation_euler = (tgt - Vector(cam.location)).to_track_quat("-Z", "Y").to_euler()
        scn.render.filepath = os.path.join(outd, "aud_%s_%s.png" % (TAG, nm))
        bpy.ops.render.render(write_still=True)
    print("SHOT", outd)
