"""裙片径向推出（push-out）：把埋在腿里的裙面顶点沿腿面法线推出来。

前置事实：芳乃私服静息就有 1044 对裙×腿相交——Tripo 把裙面 shrinkwrap 到腿上，
这不是权重问题，权重再准也救不回来。本脚本做建模级修：静息帧检测「裙顶点在腿体内」，
沿腿面最近点的法线外推 PUSH 毫米，迭代 ITER 轮，再复测 rest/pose。

用法：blender -b -P _rigcheck/skirt_pushout.py -- <glb> <sel.txt> <outdir> [PUSH=0.004] [ITER=2] [TAG=name] [DEG=60]
"""
import bpy, sys, math, os
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
glb, selfile, outd = argv[0], argv[1], argv[2]
def arg(k, d):
    for a in argv:
        if a.startswith(k + "="):
            return type(d)(a.split("=", 1)[1])
    return d
PUSH = arg("PUSH", 0.004)
ITER = arg("ITER", 2)
DEG = arg("DEG", 60)
tag = arg("TAG", "x")

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body = max([o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 500],
           key=lambda o: len(o.data.vertices))
me = body.data
mw = body.matrix_world
gn = {g.index: g.name for g in body.vertex_groups}
sel = {int(x) for x in open(selfile).read().split()}
cx = sum((mw @ v.co).x for v in me.vertices) / len(me.vertices)
cy = sum((mw @ v.co).y for v in me.vertices) / len(me.vertices)
wt = [sum(g.weight for g in v.groups if gn[g.group].startswith(("DEF-thigh", "DEF-shin")))
      for v in me.vertices]

legv = [i for i in range(len(me.vertices)) if wt[i] > 0.35 and i not in sel]
ltri = [tuple(p.vertices) for p in me.polygons if all(wt[i] > 0.35 for i in p.vertices)]


def legbvh():
    ids = sorted({i for t in ltri for i in t})
    V = [(mw @ me.vertices[i].co) for i in ids]
    ix = {i: k for k, i in enumerate(ids)}
    T = [(ix[a], ix[b], ix[c]) for a, b, c in ltri]
    return BVHTree.FromPolygons([tuple(v) for v in V], T, all_triangles=True), ix


def signed(bvh_v, p):
    """最近面法线符号距离：<0 判定在腿内。腿网格不闭合，射线奇偶法不可用。"""
    loc, nor, idx, d = bvh_v.find_nearest(p)
    if loc is None:
        return 0.0, None, None
    return (Vector(p) - Vector(loc)).dot(Vector(nor)), loc, Vector(nor)


def setpose(deg):
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
        for c in pb.constraints:
            c.mute = True
    t = arm.pose.bones.get("DEF-thigh.L")
    if t:
        t.rotation_mode = "XYZ"
        t.rotation_euler = (math.radians(deg), 0, 0)


fs_idx = [tuple([p.vertices[0]] + [p.vertices[k], p.vertices[k + 1]] for p in [])
          ] if False else []
fs_idx = []
for p in me.polygons:
    if all(i in sel for i in p.vertices):
        for k in range(1, len(p.vertices) - 1):
            fs_idx.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))


def pairs(deg):
    setpose(deg)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body.evaluated_get(dg)
    m = ev.to_mesh()
    mw2 = ev.matrix_world
    vs = [mw2 @ v.co.copy() for v in m.vertices]

    def tr(idx, base=None):
        V, T = [], []
        for it in idx:
            b = len(V)
            V.extend([tuple(vs[i]) for i in it])
            for k in range(1, len(it) - 1):
                T.append((b, b + k, b + k + 1))
        return BVHTree.FromPolygons(V, T, all_triangles=True)

    n = len(tr(fs_idx).overlap(tr([tuple(p.vertices) for p in me.polygons
                                   if all(wt[i] > 0.35 for i in p.vertices)])))
    ev.to_mesh_clear()
    return n


r0 = pairs(0)
p0 = pairs(DEG)
print("BEFORE %s rest=%d pose=%d delta=%d" % (tag, r0, p0, p0 - r0))

K = arg("K", 1.06)
MODE = arg("MODE", "inflate")

def inflate(k):
    n = 0
    for vi in sel:
        p = mw @ me.vertices[vi].co
        d = Vector((p.x - cx, p.y - cy, 0.0))
        if d.length < 1e-4:
            continue
        q = Vector((cx, cy, p.z)) + d * k
        me.vertices[vi].co = mw.inverted() @ q
        n += 1
    return n

bvh_v, ix = legbvh()
moved_total = 0
if MODE == "inflate":
    moved_total = inflate(K)
    print("INFLATE k=%.3f moved=%d" % (K, moved_total))
else:
    for it in range(ITER):
        moved = 0
        todo = []
        for vi in sel:
            p = mw @ me.vertices[vi].co
            sd, loc, nor = signed(bvh_v, p)
            if loc is None or sd >= -1e-4 or sd < -0.06:
                continue
            target = Vector(p) + nor * (-sd + PUSH)
            todo.append((vi, mw.inverted() @ target))
            moved += 1
        for vi, q in todo:
            me.vertices[vi].co = q
        bvh_v, ix = legbvh()
        moved_total += moved
        print("ITER %d moved=%d" % (it + 1, moved))
        if moved == 0:
            break

r1 = pairs(0)
p1 = pairs(DEG)
print("AFTER0 %s rest=%d pose=%d delta=%d" % (tag, r1, p1, p1 - r1))
if arg("BLEND", 0):
    tl = body.vertex_groups.get("DEF-thigh.L"); tg = body.vertex_groups.get("DEF-thigh.R")
    half = 0.10
    for vi in sel:
        for g in list(me.vertices[vi].groups):
            body.vertex_groups[g.group].remove([vi])
        t = max(0.0, min(1.0, ((mw @ me.vertices[vi].co).x - cx + half) / (2 * half)))
        tl.add([vi], t, "ADD"); tg.add([vi], 1.0 - t, "ADD")
    r1 = pairs(0); p1 = pairs(DEG)
    print("AFTER0+BLEND %s rest=%d pose=%d delta=%d" % (tag, r1, p1, p1 - r1))
print("AFTER  %s rest=%d pose=%d delta=%d moved=%d push=%.4f" % (tag, r1, p1, p1 - r1, moved_total, PUSH))
print("SUMMARY %s rest %d->%d pose %d->%d" % (tag, r0, r1, p0, p1))

out = os.path.join(outd, "pushout_%s.glb" % tag)
bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", use_selection=False)
print("EXPORT", out)
