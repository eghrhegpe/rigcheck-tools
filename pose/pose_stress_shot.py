# -*- coding: utf-8 -*-
"""pose_stress_shot.py — 极限姿态特写：把 walk 循环换不出来的破绽，用一个深折姿态逼出来。

    blender -b x.blend -P _rigcheck/pose/pose_stress_shot.py -- --outdir DIR --tag v3 \
        [--stress ankle|knee|wrist|shoulder|all] [--side L] [--res 760] [--scale 0.42] [--anim 0]

为什么：正弦步态在大腿/小腿角差 <20° 时，刚性长棍与真弯折长得一样；只有深折（thigh 55°/shin -80°）
才能把「缺链」放大成可见位移。默认不挂 action（--anim 0），确保测的是姿态而非动画。
"""
import tempfile
import bpy, sys, os, math
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.cli import payload as _argv  # noqa: E402
from pose import pose_util
from core.view_cam import aim_at  # noqa: E402

argv = _argv()
def kv(k, d=""): return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d

outdir = kv("outdir", os.path.join(tempfile.gettempdir(), "stress")); tag = kv("tag", "stress")
side = kv("side", "L"); res = int(kv("res", "760")); anim = kv("anim", "0") == "1"
which = kv("stress", "all")
PRESET = {
 "ankle":   ([("DEF-thigh",55),("DEF-shin",-80),("DEF-foot",30)], 0.30, "DEF-foot", "side"),
 "knee":    ([("DEF-thigh",70),("DEF-shin",-110)], 0.40, "DEF-shin", "side"),
 "wrist":   ([("DEF-upper_arm",60),("DEF-forearm",90),("DEF-hand",20)], 0.26, "DEF-hand", "front"),
 "shoulder":([("DEF-upper_arm",120)], 0.55, "DEF-upper_arm", "front"),
}
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
if not anim and arm.animation_data:
    arm.animation_data.action = None
    for t in arm.animation_data.nla_tracks: t.mute = True

sc = bpy.context.scene
os.makedirs(outdir, exist_ok=True)
cam_d = bpy.data.cameras.new("SC"); cam = bpy.data.objects.new("SC", cam_d)
sc.collection.objects.link(cam); sc.camera = cam; cam_d.type = "ORTHO"
sc.render.engine = "BLENDER_WORKBENCH"; sc.render.resolution_x = res; sc.render.resolution_y = res
try:
    sc.display.shading.color_type = "TEXTURE"; sc.display.shading.light = "STUDIO"
except (AttributeError, TypeError): pass

def apply(spec):
    for pb in arm.pose.bones:
        pb.rotation_mode = "XYZ"; pb.rotation_euler = (0, 0, 0)
    for n, deg in spec:
        name = n if n.endswith((".L", ".R")) else "%s.%s" % (n, side)
        pb = arm.pose.bones.get(name)
        if not pb: print("MISS", name); continue
        e = list(pb.rotation_euler); e[0] = math.radians(deg); pb.rotation_euler = e
    arm.update_tag()
    sc.frame_set(sc.frame_current)
    bpy.context.view_layer.update()

for k in (list(PRESET) if which == "all" else [which]):
    spec, scale, tgt_b, view = PRESET[k]
    apply([(n, d) for n, d in spec])
    jb = arm.pose.bones[tgt_b + "." + side]
    tgt = (arm.matrix_world @ jb.head).copy()
    cam_d.ortho_scale = scale
    dirv = Vector((0, -1, 0)) if view == "side" else Vector((1, 0, 0))
    cam.location = tgt + dirv * 1.0
    aim_at(cam, tgt)
    sc.render.filepath = os.path.join(outdir, "%s_%s.png" % (tag, k))
    bpy.ops.render.render(write_still=True)
    dg = bpy.context.evaluated_depsgraph_get()
    ae = arm.evaluated_get(dg)
    print("R", sc.render.filepath, "evaluated shin head:", [round(x,3) for x in ae.pose.bones["DEF-shin."+side].head], "ortho", cam_d.ortho_scale)
