"""交付件复检：重新载入导出的 GLB，独立验证权重、骨数、穿模与渲染。

与生成端不同进程，走 glTF 往返，能抓到「导出丢权重 / 拓扑被改 / 骨名被改」这类问题。

用法：blender -b -P _rigcheck/verify_delivery.py -- <glb> <sel.txt> <outdir> [TAG=name]
"""
from pathlib import Path

import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))  # -P 不把脚本目录放进 sys.path
from core.cli import payload as _argv  # noqa: E402
from core.skirt_bvh import collide
from core.weight import LEG_FACE_W, leg_face_weight, group_name_map   # 唯一实现：evaluated 世界坐标 + 两组面集求交
import bpy, sys, os, math
from core.pose import reset_pose, set_bone_euler  # noqa: E402  （唯一实现：core/pose.py）
from core.view_cam import aim_at  # noqa: E402
from collections import Counter
from mathutils import Matrix
from mathutils.bvhtree import BVHTree

argv = _argv()
glb, selfile, outd = argv[0], argv[1], argv[2]
tag = next((a.split("=", 1)[1] for a in argv if a.startswith("TAG=")), "x")

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
body = max(meshes, key=lambda o: len(o.data.vertices))
me = body.data
mw = body.matrix_world
gn = group_name_map(body)
sel = {int(x) for x in Path(selfile).read_text(encoding="utf-8").split()}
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

wt = leg_face_weight(me, gn)
fs, ft = [], []
for p in me.polygons:
    if all(i in sel for i in p.vertices):
        for k in range(1, len(p.vertices) - 1):
            fs.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
    if all(wt[i] > LEG_FACE_W for i in p.vertices):
        for k in range(1, len(p.vertices) - 1):
            ft.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
print("FACES skirt=%d leg=%d" % (len(fs), len(ft)))


def setpose(deg):
    reset_pose(arm)   # 唯一实现：core/pose.py
    set_bone_euler(arm, "DEF-thigh.L", deg)


def pairs(deg):
    setpose(deg)
    return len(collide(body, fs, ft))   # 唯一实现：core.skirt_bvh.collide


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
aim_at(cam, (mx, my, 0.5))
scn.render.filepath = os.path.join(outd, "verify_%s.png" % tag)
bpy.ops.render.render(write_still=True)
print("VERIFY_SHOT", scn.render.filepath)
