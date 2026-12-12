"""同一裙岛、同一 60° 姿态，多种权重方案的并排渲染 QA。

透视和几何读数会打架（对数降、深度升），最终还是要看图：裙子有没有被拖走、
腰线有没有被撕、破口是「一整片顶着」还是「一处扎穿」。

用法：blender -b -P _rigcheck/skirt_mode_qa.py -- <glb> <zcap> <outdir> [MODES=orig,blend,pelvis] [TAG=x]
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os, sys
import rigcheck_util as ru  # noqa: E402
import bpy, sys, math, os, bmesh
from core.pose import pose_one_bone  # noqa: E402  （清姿+单骨摆位唯一实现：core/pose.py）
from collections import Counter
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
glb, zcap, outd = argv[0], float(argv[1]), argv[2]
def arg(k, d):
    return ru.cliop(argv, k, d, eq=True)
import os as _os
import os, sys
from core.skirt_bvh import clear_weights
MODES = _os.environ.get("MODES") or arg("MODES", "orig,blend,pelvis")
tag = arg("TAG", "x")
DEG = arg("DEG", 60)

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
    isl.append(sorted({vi for fi in fs for vi in me.polygons[fi].vertices}))
bm.free()
ACC = ("DEF-pelvis", "DEF-thigh", "DEF-spine")
cand = []
for vs in isl:
    if len(vs) < 200: continue
    zs = [co[i].z for i in vs]
    if min(zs) < 0.25 or max(zs) > zcap or (max(zs) - min(zs)) < 0.10: continue
    rr = [math.hypot(co[i].x - cx, co[i].y - cy) for i in vs]
    if max(rr) < 0.115: continue
    bins = len({int((math.atan2(co[i].y - cy, co[i].x - cx) + math.pi) / (2 * math.pi) * 36) % 36 for i in vs})
    if bins < 18: continue
    if Counter((top1[i] or "-").split(".")[0] for i in vs).most_common(1)[0][0] not in ACC: continue
    cand.append((len(vs), vs))
cand.sort(key=lambda t: -t[0])
skirtV = cand[0][1]
Z0, Z1 = min(co[i].z for i in skirtV), max(co[i].z for i in skirtV)
print("SKIRT %d z %.2f-%.2f" % (len(skirtV), Z0, Z1))
snap = {i: [(g.group, g.weight) for g in me.vertices[i].groups] for i in skirtV}
tl = body.vertex_groups["DEF-thigh.L"]; tg = body.vertex_groups["DEF-thigh.R"]
gp = body.vertex_groups.get("DEF-pelvis.L") or body.vertex_groups.get("DEF-pelvis")

def clean():
    clear_weights(body, me, skirtV)   # 唯一实现：core.skirt_bvh.clear_weights
def restore():
    clean()
    for i, gs in snap.items():
        for gi, w in gs:
            body.vertex_groups[gi].add([i], w, "REPLACE")
def wxy(i):
    half = 0.10
    return max(0.0, min(1.0, ((mw @ me.vertices[i].co).x - cx + half) / (2 * half)))
def smooth(t):
    t = max(0.0, min(1.0, t)); return t * t * (3 - 2 * t)
def apply(mode):
    restore()
    if mode == "orig":
        return
    clean()
    if mode == "blend":
        for i in skirtV:
            t = wxy(i); tl.add([i], t, "ADD"); tg.add([i], 1.0 - t, "ADD")
    elif mode == "pelvis":
        for i in skirtV:
            gp.add([i], 1.0, "REPLACE")
    elif mode == "grad":
        for i in skirtV:
            f = smooth((Z1 - co[i].z) / max(1e-6, Z1 - Z0)); t = wxy(i)
            gp.add([i], 1.0 - f, "ADD")
            if f > 1e-4:
                tl.add([i], f * t, "ADD"); tg.add([i], f * (1 - t), "ADD")
    elif mode == "lower":
        zc = Z0 + 0.62 * (Z1 - Z0); band = 0.22 * (Z1 - Z0)
        for i in skirtV:
            f = smooth((zc + band - co[i].z) / (2 * band))
            if f <= 1e-4:
                for gi, w in snap[i]:
                    body.vertex_groups[gi].add([i], w, "REPLACE")
            else:
                t = wxy(i)
                gp.add([i], 1.0 - f, "ADD")
                tl.add([i], f * t, "ADD"); tg.add([i], f * (1 - t), "ADD")


scn = bpy.context.scene
scn.render.engine = "BLENDER_WORKBENCH"
scn.display.shading.light = "STUDIO"
scn.display.shading.color_type = "SINGLE"
scn.display.shading.single_color = (0.80, 0.79, 0.77)
scn.render.resolution_x = 660; scn.render.resolution_y = 860
scn.world = bpy.data.worlds.new("W") if not scn.world else scn.world
scn.world.color = (1, 1, 1)
cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd)
scn.collection.objects.link(cam); scn.camera = cam
cd.type = "ORTHO"; cd.ortho_scale = 1.05
xs = [c.x for c in co]; ys = [c.y for c in co]; zs = [c.z for c in co]
mx, my, mz = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2
pose_one_bone(arm, "DEF-thigh.L", DEG)
shots = []
for mode in MODES.split(","):
    apply(mode)
    for nm, ang in (("side", 0.0), ("q34", -0.9)):
        cam.location = (mx + 3 * math.cos(ang), my + 3 * math.sin(ang), mz)
        cam.rotation_euler = (Vector((mx, my, mz)) - Vector(cam.location)).to_track_quat("-Z", "Y").to_euler()
        p = os.path.join(outd, "qa_%s_%s_%s.png" % (tag, mode, nm))
        scn.render.filepath = p
        bpy.ops.render.render(write_still=True)
        shots.append(p)
    print("SHOT", mode, "ok")
print("SHOTS", ";".join(shots))
