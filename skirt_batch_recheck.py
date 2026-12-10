"""全量重测：7 件在新口径下的干净基线（对数 + 深度双读数）。

新口径（§11.18）：
  - 裙 = 单个自然岛（bins ≥18、主导骨 ∈ {pelvis,thigh,spine}、z 起 ≥0.25、z 止 ≤ zcap），取顶点最多者；
  - 腿 = 到 thigh/shin/foot 骨段距离 < RL、且不属于裙岛的面（纯几何，不看权重）；
  - 指标 = BVH 三角对数（旧指标，噪声大）+ 裙顶点入腿数 / 最大深度 / p95（新指标，稳）；
  - 同一进程内测 A（原件权重）与 B（BLEND 角向混合），腿面集合与裙岛全程不变。

用法：blender -b -P _rigcheck/skirt_batch_recheck.py -- <glb> <zcap> [TAG=name] [DEG=60] [RL=0.09] [HM=0.10]
"""
import bpy, sys, math, bmesh
from collections import Counter
from mathutils import Matrix
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
glb, zcap = argv[0], float(argv[1])
def arg(k, d):
    for a in argv:
        if a.startswith(k + "="):
            return type(d)(a.split("=", 1)[1])
    return d
tag = arg("TAG", "x")
DEG = arg("DEG", 60)
RL = arg("RL", 0.09)
HM = arg("HM", 0.10)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = body.data
mw = body.matrix_world
gn = {g.index: g.name for g in body.vertex_groups}
n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
cx = sum(c.x for c in co) / n
cy = sum(c.y for c in co) / n
zmin = min(c.z for c in co)
H = max(c.z for c in co) - zmin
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

ACC = ("DEF-pelvis", "DEF-thigh", "DEF-spine")
cand = []
for d in isl:
    vs = d["verts"]
    if len(vs) < 200: continue
    zs = [co[i].z for i in vs]
    if min(zs) < 0.25 or max(zs) > zcap or (max(zs) - min(zs)) < HM: continue
    rr = [math.hypot(co[i].x - cx, co[i].y - cy) for i in vs]
    if max(rr) < 0.115: continue
    bins = len({int((math.atan2(co[i].y - cy, co[i].x - cx) + math.pi) / (2 * math.pi) * 36) % 36 for i in vs})
    if bins < 18: continue
    maj = Counter((top1[i] or "-").split(".")[0] for i in vs).most_common(1)[0][0]
    if maj not in ACC: continue
    cand.append((len(vs), bins, d))
if not cand:
    print("ROW %s NOSEL" % tag); sys.exit()
cand.sort(key=lambda t: -t[0])
skirt = cand[0][2]
skirtV = set(skirt["verts"])
print("SKIRT %s isl=%d bins=%d z %.2f-%.2f islands_ok=%d" %
      (tag, len(skirtV), cand[0][1], min(co[i].z for i in skirtV), max(co[i].z for i in skirtV), len(cand)))

AX = []
for nm in ("DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-foot.R"):
    b = arm.data.bones.get(nm)
    if b:
        AX.append((mw @ b.head_local, mw @ b.tail_local))
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.geom import seg_dist as dseg  # noqa: E402  （唯一实现：core/geom.py）
legV = {i for i in range(n) if i not in skirtV and min(dseg(co[i], h, t) for h, t in AX) < RL}
legF = [p.index for p in me.polygons if all(i in legV for i in p.vertices)]
fs_idx = []
for fi in skirt["faces"]:
    p = me.polygons[fi]
    for k in range(1, len(p.vertices) - 1):
        fs_idx.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
ft_idx = []
for fi in legF:
    p = me.polygons[fi]
    for k in range(1, len(p.vertices) - 1):
        ft_idx.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
print("SETS %s skirtV=%d skirtF=%d legV=%d legF=%d" % (tag, len(skirtV), len(fs_idx), len(legV), len(ft_idx)))

snap = {i: [(g.group, g.weight) for g in me.vertices[i].groups] for i in skirtV}
tl = body.vertex_groups.get("DEF-thigh.L")
tg = body.vertex_groups.get("DEF-thigh.R")
def restore():
    for i, gs in snap.items():
        for g in list(me.vertices[i].groups):
            body.vertex_groups[g.group].remove([i])
        for gi, w in gs:
            body.vertex_groups[gi].add([i], w, "REPLACE")
import os as _os
MODES = _os.environ.get("MODES") or arg("MODES", "orig,blend")
gp = body.vertex_groups.get("DEF-pelvis.L") or body.vertex_groups.get("DEF-pelvis")
zs_sk = [co[i].z for i in skirtV]
Z0, Z1 = min(zs_sk), max(zs_sk)

def clean():
    for i in skirtV:
        for g in list(me.vertices[i].groups):
            body.vertex_groups[g.group].remove([i])

def wxy(i):
    half = 0.10
    return max(0.0, min(1.0, ((mw @ me.vertices[i].co).x - cx + half) / (2 * half)))

def smooth(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)

def apply_weights(mode):
    clean()
    if mode == "blend":
        for i in skirtV:
            t = wxy(i); tl.add([i], t, "ADD"); tg.add([i], 1.0 - t, "ADD")
    elif mode == "pelvis":
        for i in skirtV:
            gp.add([i], 1.0, "REPLACE")
    elif mode == "grad":
        for i in skirtV:
            f = smooth((Z1 - co[i].z) / max(1e-6, Z1 - Z0))   # 越低越跟腿
            t = wxy(i)
            gp.add([i], 1.0 - f, "ADD")
            if f > 1e-4:
                tl.add([i], f * t, "ADD"); tg.add([i], f * (1 - t), "ADD")
    elif mode == "lower":
        zc = Z0 + 0.62 * (Z1 - Z0); band = 0.22 * (Z1 - Z0)
        for i in skirtV:
            f = smooth((zc + band - co[i].z) / (2 * band))    # 下摆跟腿、腰段保留原件
            if f <= 1e-4:
                for gi, w in snap[i]:
                    body.vertex_groups[gi].add([i], w, "REPLACE")
                continue
            t = wxy(i)
            gp.add([i], 1.0 - f, "ADD")
            tl.add([i], f * t, "ADD"); tg.add([i], f * (1 - t), "ADD")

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
    pairs = len(tr(fs_idx).overlap(lv))
    dep = []
    for i in skirtV:
        loc, nor, idx2, _ = lv.find_nearest(vs[i])
        if loc is None: continue
        s = (vs[i] - loc).dot(nor)
        if s < 0: dep.append(-s)
    dep.sort()
    ev.to_mesh_clear()
    p95 = dep[int(0.95 * len(dep))] * 1000 if dep else 0.0
    mx = dep[-1] * 1000 if dep else 0.0
    return pairs, len(dep), mx, p95

for mode in MODES.split(","):
    if mode != "orig":
        apply_weights(mode)
    r = measure(0)
    p = measure(DEG)
    print("ROW %s %-5s pairs rest=%d pose=%d delta=%d | inside rest=%d pose=%d max=%.1f p95=%.1f" %
          (tag, mode, r[0], p[0], p[0] - r[0], r[1], p[1], p[2], p[3]))
    restore()
