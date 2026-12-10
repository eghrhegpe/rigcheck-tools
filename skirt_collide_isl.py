"""按「岛」定义腿面，再量裙×腿穿模——修掉权重视图把裙算进腿的污染。

旧口径：腿面 = 顶点 thigh+shin 权重 > 0.35 的面。
问题：AI 资产的裙本身就绑在 thigh 上（芳乃私服 86% 顶点 top1=thigh），
于是「腿面集合」里混进了裙面，量出来的是裙×裙自交（褶皱互穿），不是穿腿。

新口径：腿 = 岛身份。岛内多数顶点主导骨 ∈ {shin, foot}，且岛底 z < 0.25H。
裙 = 指定 sel 所在的岛（整岛，不切带子）。

用法：blender -b -P _rigcheck/skirt_collide_isl.py -- <glb> <sel.txt> [DEG=60] [TAG=name]
"""
import bpy, sys, math, bmesh
from collections import Counter
from mathutils import Matrix
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
glb, selfile = argv[0], argv[1]
def arg(k, d):
    for a in argv:
        if a.startswith(k + "="):
            return type(d)(a.split("=", 1)[1])
    return d
DEG = arg("DEG", 60)
tag = arg("TAG", "x")

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = body.data
mw = body.matrix_world
gn = {g.index: g.name for g in body.vertex_groups}
n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
zmin = min(c.z for c in co); H = max(c.z for c in co) - zmin
sel = {int(x) for x in open(selfile).read().split()}
top1 = [None] * n
for v in me.vertices:
    gs = list(v.groups)
    if gs:
        top1[v.index] = gn[max(gs, key=lambda g: g.weight).group]

bm = bmesh.new(); bm.from_mesh(me)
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
    vs = sorted({vi for fi in fs for vi in me.polygons[fi].vertices})
    isl.append({"faces": fs, "verts": vs})
bm.free()

# 裙岛 = 包含最多 sel 顶点的岛
best = max(isl, key=lambda d: len(set(d["verts"]) & sel))
skirtV = set(best["verts"])
print("SKIRT_ISL n=%d faces=%d  (sel %d, 覆盖率 %.0f%%)" %
      (len(skirtV), len(best["faces"]), len(sel), 100.0 * len(skirtV & sel) / max(1, len(sel))))

# 腿面：到 thigh/shin/foot 骨段距离 < 0.09m，且不在裙岛内（不靠权重，避免把裙算进腿）
AX = []
for nm in ("DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-foot.R"):
    b = arm.data.bones.get(nm)
    if b:
        AX.append((mw @ b.head_local, mw @ b.tail_local))

__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.geom import seg_dist as dseg  # noqa: E402  （唯一实现：core/geom.py）

RL = arg("RL", 0.09)
legv_ok = {}
for i in range(n):
    if i in skirtV:
        legv_ok[i] = False
        continue
    legv_ok[i] = min(dseg(co[i], h, t) for h, t in AX) < RL
legF = [p.index for p in me.polygons if all(legv_ok[i] for i in p.vertices)]
legV = {i for i in range(n) if legv_ok[i]}
print("LEG_BY_BONE verts=%d faces=%d (r<%.3fm)" % (len(legV), len(legF), RL))
fs_idx = []
for fi in best["faces"]:
    p = me.polygons[fi]
    for k in range(1, len(p.vertices) - 1):
        fs_idx.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
ft_idx = []
for fi in legF:
    p = me.polygons[fi]
    for k in range(1, len(p.vertices) - 1):
        ft_idx.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
print("FACES skirt=%d leg=%d" % (len(fs_idx), len(ft_idx)))


def setpose(deg):
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
        for c in pb.constraints:
            c.mute = True
    t = arm.pose.bones.get("DEF-thigh.L")
    if t:
        t.rotation_mode = "XYZ"
        t.rotation_euler = (math.radians(deg), 0, 0)
    bpy.context.view_layer.update()


def measure(deg):
    setpose(deg)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body.evaluated_get(dg)
    m = ev.to_mesh()
    mw2 = ev.matrix_world
    vs = [mw2 @ v.co.copy() for v in m.vertices]

    def tr(idx):
        V, T = [], []
        for it in idx:
            b = len(V)
            V.extend([tuple(vs[i]) for i in it])
            for k in range(1, len(it) - 1):
                T.append((b, b + k, b + k + 1))
        return BVHTree.FromPolygons(V, T, all_triangles=True)
    lv = tr(ft_idx)
    br = tr(fs_idx)
    pairsN = len(br.overlap(lv))
    deep = 0
    depths = []
    for i in skirtV:
        loc, nor, idx, dd = lv.find_nearest(vs[i])
        if loc is None:
            continue
        s = (vs[i] - loc).dot(nor)
        if s < 0:
            depths.append(-s)
    depths.sort()
    p95 = depths[int(0.95 * len(depths))] if depths else 0.0
    ev.to_mesh_clear()
    return pairsN, len(depths), (depths[-1] if depths else 0.0), p95


r = measure(0)
p = measure(DEG)
print("PAIR %s rest=%d pose=%d delta=%d" % (tag, r[0], p[0], p[0] - r[0]))
print("INTO %s rest(inside=%d max=%.2fmm p95=%.2fmm) pose(inside=%d max=%.2fmm p95=%.2fmm)" %
      (tag, r[1], r[2] * 1000, r[3] * 1000, p[1], p[2] * 1000, p[3] * 1000))
