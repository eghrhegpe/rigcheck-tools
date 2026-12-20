"""A/B 渲染 QA：同一选点、同一姿态，只换权重；穿透面染红并 2x2 出图。

面板：左列=原件权重，右列=BLEND 权重；上行=侧面，下行=前 3/4。
红=当前帧参与穿透的裙面。红越少越好，形状塌陷/撕裂直接判死。

用法：blender -b -P _rigcheck/skirt_ab_qa.py -- <glb> <sel.txt> <out.png> [TAG=name] [DEG=60]
"""
import tempfile
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os, sys
from core.skirt_bvh import bvh_tris
from core.weight import LEG_FACE_W, leg_face_weight   # 唯一实现：炸三角+建树（原 9 处 `def tr` 各写一遍）
import bpy, sys, math, os
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
glb, selfile, outpng = argv[0], argv[1], argv[2]
tag = next((a.split("=", 1)[1] for a in argv if a.startswith("TAG=")), "x")
DEG = int(next((a.split("=", 1)[1] for a in argv if a.startswith("DEG=")), 60))

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body = max([o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 500],
           key=lambda o: len(o.data.vertices))
me = body.data
mw = body.matrix_world
gn = {g.index: g.name for g in body.vertex_groups}
sel = {int(x) for x in Path(selfile).read_text(encoding="utf-8").split()}
cx = sum((mw @ v.co).x for v in me.vertices) / len(me.vertices)
cy = sum((mw @ v.co).y for v in me.vertices) / len(me.vertices)
wt = leg_face_weight(me, gn)

fs_idx, ft_idx = [], []
for p in me.polygons:
    if all(i in sel for i in p.vertices):
        for k in range(1, len(p.vertices) - 1):
            fs_idx.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
    if all(wt[i] > LEG_FACE_W for i in p.vertices):
        for k in range(1, len(p.vertices) - 1):
            ft_idx.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))

snap = {i: [(g.group, g.weight) for g in me.vertices[i].groups] for i in sel}
tl = body.vertex_groups.get("DEF-thigh.L")
tg = body.vertex_groups.get("DEF-thigh.R")
gp = body.vertex_groups.get("DEF-pelvis.L") or body.vertex_groups.get("DEF-pelvis")


def restore():
    for i, gs in snap.items():
        for grp in list(me.vertices[i].groups):
            body.vertex_groups[grp.group].remove([i])
        for gi, w in gs:
            body.vertex_groups[gi].add([i], w, "REPLACE")


def wipe(i):
    for grp in list(me.vertices[i].groups):
        body.vertex_groups[grp.group].remove([i])


def apply_blend():
    half = 0.10
    for i in sel:
        wipe(i)
        x = (mw @ me.vertices[i].co).x - cx
        t = max(0.0, min(1.0, (x + half) / (2 * half)))
        tl.add([i], t, "ADD")
        tg.add([i], 1.0 - t, "ADD")


def setpose(deg):
    from core.pose import reset_pose, set_bone_euler   # 唯一实现：core/pose.py（清 basis + 静音约束）
    reset_pose(arm)
    set_bone_euler(arm, "DEF-thigh.L", deg)


col = me.color_attributes.new(name="hit", type="BYTE_COLOR", domain="CORNER") if not me.color_attributes else me.color_attributes[0]


def evaluate(deg):
    setpose(deg)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body.evaluated_get(dg)
    m = ev.to_mesh()
    mw2 = ev.matrix_world
    vs = [mw2 @ v.co.copy() for v in m.vertices]

    tr = lambda idx: bvh_tris(vs, idx, with_faces=True)   # 唯一实现，顺带返面来源

    br, MS = tr(fs_idx)
    bl, _ = tr(ft_idx)
    ov = br.overlap(bl)
    hit = set()
    for a, _b in ov:
        hit.update(MS[a])
    ev.to_mesh_clear()
    return len(ov), hit


def paint(hit):
    data = col.data
    for pi, p in enumerate(me.polygons):
        red = any(v in hit for v in p.vertices)
        c = (1.0, 0.10, 0.06, 1.0) if red else (0.78, 0.77, 0.75, 1.0)
        for li in p.loop_indices:
            data[li].color = c


scn = bpy.context.scene
scn.render.engine = "BLENDER_WORKBENCH"
scn.display.shading.light = "STUDIO"
scn.display.shading.color_type = "VERTEX"
scn.display.shading.show_shadows = True
scn.render.resolution_x = 700
scn.render.resolution_y = 900
scn.render.film_transparent = False
scn.world = bpy.data.worlds.new("W") if not scn.world else scn.world
scn.world.color = (1, 1, 1)

cam_d = bpy.data.cameras.new("C")
cam = bpy.data.objects.new("C", cam_d)
scn.collection.objects.link(cam)
scn.camera = cam
cam_d.type = "ORTHO"

xs = [(mw @ v.co).x for v in me.vertices]
ys = [(mw @ v.co).y for v in me.vertices]
zs = [(mw @ v.co).z for v in me.vertices]
mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
cz = (min(zs) + max(zs)) / 2


def shoot(path, ang, scale=1.15):
    r = 3.0
    cam_d.ortho_scale = scale
    cam.location = (mx + r * math.cos(ang), my + r * math.sin(ang), cz)
    cam.rotation_euler = (Vector((mx, my, cz)) - Vector(cam.location)).to_track_quat("-Z", "Y").to_euler()
    scn.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return path


panels = []
for label in ("orig", "blend"):
    if label == "blend":
        apply_blend()
    n, hit = evaluate(DEG)
    paint(hit)
    print("QA %-5s %s deg=%d pairs=%d hitverts=%d" % (label, tag, DEG, n, len(hit)))
    panels.append(shoot(os.path.join(tempfile.gettempdir(), "qa_%s_%s_side.png") % (tag, label), 0.0))
    panels.append(shoot(os.path.join(tempfile.gettempdir(), "qa_%s_%s_q34.png") % (tag, label), -0.95))
    restore()

print("QA_PANELS", ";".join(panels))
