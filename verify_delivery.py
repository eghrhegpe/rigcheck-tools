"""交付件复检：重新载入导出的 GLB，独立验证权重、骨数、穿模与渲染。

与生成端不同进程，走 glTF 往返，能抓到「导出丢权重 / 拓扑被改 / 骨名被改」这类问题。

用法：blender -b -P _rigcheck/verify_delivery.py -- <glb> <sel.txt> <outdir> [TAG=name]
"""
import bpy, sys, os, math
from collections import Counter
from mathutils import Matrix
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
glb, selfile, outd = argv[0], argv[1], argv[2]
tag = next((a.split("=", 1)[1] for a in argv if a.startswith("TAG=")), "x")

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
body = max(meshes, key=lambda o: len(o.data.vertices))
me = body.data
mw = body.matrix_world
gn = {g.index: g.name for g in body.vertex_groups}
sel = {int(x) for x in open(selfile).read().split()}
print("MESHES n=%d total_obj=%d" % (len(meshes), len(bpy.data.objects)))
print("BONES %d  VERTS %d  VGROUPS %d" % (len(arm.data.bones), len(me.vertices), len(body.vertex_groups)))

sumL = sumR = 0.0
top = Counter()
for i in sel:
    v = me.vertices[i]
    wl = sum(g.weight for g in v.groups if gn[g.group] == "DEF-thigh.L")
    wr = sum(g.weight for g in v.groups if gn[g.group] == "DEF-thigh.R")
    sumL += wl
    sumR += wr
    if v.groups:
        top[gn[max(v.groups, key=lambda g: g.weight).group]] += 1
print("SEL %d  sum(wL)=%.1f sum(wR)=%.1f  top1=%s" % (len(sel), sumL, sumR, dict(top.most_common(3))))

wt = [sum(g.weight for g in v.groups if gn[g.group].startswith(("DEF-thigh", "DEF-shin")))
      for v in me.vertices]
fs, ft = [], []
for p in me.polygons:
    if all(i in sel for i in p.vertices):
        for k in range(1, len(p.vertices) - 1):
            fs.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
    if all(wt[i] > 0.35 for i in p.vertices):
        for k in range(1, len(p.vertices) - 1):
            ft.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
print("FACES skirt=%d leg=%d" % (len(fs), len(ft)))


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


def pairs(deg):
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

    n = len(tr(fs).overlap(tr(ft)))
    ev.to_mesh_clear()
    return n


r = pairs(0)
for d in (60, 90):
    p = pairs(d)
    print("VERIFY %s deg=%d rest=%d pose=%d delta=%d" % (tag, d, r, p, p - r))

scn = bpy.context.scene
scn.render.engine = "BLENDER_WORKBENCH"
scn.display.shading.light = "STUDIO"
scn.display.shading.color_type = "SINGLE"
scn.display.shading.single_color = (0.80, 0.79, 0.77)
scn.render.resolution_x = 760
scn.render.resolution_y = 960
scn.world = bpy.data.worlds.new("W") if not scn.world else scn.world
scn.world.color = (1, 1, 1)
cam_d = bpy.data.cameras.new("C")
cam = bpy.data.objects.new("C", cam_d)
scn.collection.objects.link(cam)
scn.camera = cam
cam_d.type = "ORTHO"
cam_d.ortho_scale = 1.12
xs = [(mw @ v.co).x for v in me.vertices]
ys = [(mw @ v.co).y for v in me.vertices]
mx, my = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
setpose(60)
cam.location = (mx + 3, my, 0.5)
from mathutils import Vector
cam.rotation_euler = (Vector((mx, my, 0.5)) - Vector(cam.location)).to_track_quat("-Z", "Y").to_euler()
scn.render.filepath = os.path.join(outd, "verify_%s.png" % tag)
bpy.ops.render.render(write_still=True)
print("VERIFY_SHOT", scn.render.filepath)
