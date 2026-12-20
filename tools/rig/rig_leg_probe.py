"""腿姿可靠性探针：摆单骨（可多根）→ 全 62 件边长伸长扫描 + 热力/素模各一张。

    blender -b x.blend -P tools/rig/rig_leg_probe.py -- --poses DEF-thigh.L:90,DEF-shin.L:-90 --tag raiseL \
        --out shots/legs
"""
import tempfile
import sys, os, math
import bpy, numpy as np
_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))) if "__file__" in dir() else os.getcwd()
sys.path.insert(0, _ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) if "__file__" in dir() else os.getcwd())
from core.cli import payload as _argv  # noqa: E402
from riglib import pick_armature, clear_pose
from core.mesh_scan import mesh_edges  # noqa: E402
from core import pose_util

argv = _argv()
def kv(k, d=""):
    return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d

poses = kv("poses", "DEF-thigh.L:90").split(",")
tag = kv("tag", "pose")
out = kv("out", os.path.join(tempfile.gettempdir(), "legs"))
os.makedirs(out, exist_ok=True)

arm = pick_armature()
clear_pose(arm, keep_mode=True)
bpy.context.view_layer.update()

for spec in poses:
    name, deg = spec.rsplit(":", 1)
    pb = arm.pose.bones[name]
    pose_util.mute(pb)
    pose_util.set_world(pb, "x", float(deg))
bpy.context.view_layer.update()

dg = bpy.context.evaluated_depsgraph_get()
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.data and not o.name.startswith("WGT-")]
rest, posed, EA = [], [], []
for o in meshes:
    me = o.data
    M = np.array(o.matrix_world.to_3x3()); t = np.array(o.matrix_world.translation)
    r = np.array([v.co[:] for v in me.vertices]) @ M.T + t
    ev = o.evaluated_get(dg)
    p = np.array([v.co[:] for v in ev.data.vertices]) @ M.T + t
    e = mesh_edges(me)
    el = (np.linalg.norm(p[e[:, 0]] - p[e[:, 1]], axis=1) - np.linalg.norm(r[e[:, 0]] - r[e[:, 1]], axis=1)) * 1000
    rest.append(r); posed.append(p)
    EA.append(np.c_[el, (p[e[:, 0]] + p[e[:, 1]]) / 2, np.full(len(el), len(EA))])
    attr = me.color_attributes.get("heat") or me.color_attributes.new("heat", "FLOAT_COLOR", "POINT")
    vh = np.zeros(len(me.vertices))
    np.maximum.at(vh, e[:, 0], el); np.maximum.at(vh, e[:, 1], el)
    t2 = np.clip(vh, 0, 20) / 20.0
    stops = [0.0, .2, .4, .55, .7, .85, 1.0]
    rgb = np.stack([np.interp(t2, stops, [0.10, 0.10, 0.10, 0.30, 0.95, 1.00, 1.00]),
                    np.interp(t2, stops, [0.14, 0.35, 0.75, 0.95, 0.90, 0.45, 0.05]),
                    np.interp(t2, stops, [0.30, 0.85, 0.55, 0.10, 0.05, 0.05, 0.05])], 1) ** 2.2
    col = np.ones((len(me.vertices), 4)); col[:, :3] = rgb
    attr.data.foreach_set("color", col.ravel())

R = np.concatenate(rest); P = np.concatenate(posed); EX = np.concatenate(EA)
names = {i: o.name for i, o in enumerate(meshes)}
order = np.argsort(-EX[:, 0])[:6]
for k in order:
    print("TOP %.2fmm %s mid=(%.3f,%.3f,%.3f)" % (EX[k, 0], names[int(EX[k, 4])][-4:], EX[k, 1], EX[k, 2], EX[k, 3]))
print("SUMMARY %s max=%.2fmm p999=%.2f over6=%d over10.47=%d" %
      (tag, EX[:, 0].max(), np.percentile(EX[:, 0], 99.9), (EX[:, 0] > 6).sum(), (EX[:, 0] > 10.47).sum()))

sc = bpy.context.scene
sc.render.engine = "BLENDER_WORKBENCH"
sc.display.shading.light = "STUDIO"
sc.display.shading.show_cavity = False
sc.display.shading.background_type = "VIEWPORT"
sc.display.shading.background_color = (0.12, 0.12, 0.14)
sc.view_settings.view_transform = "Standard"
sc.render.resolution_x = 900; sc.render.resolution_y = 900
sc.render.image_settings.file_format = "PNG"
cd = bpy.data.cameras.new("C"); cd.type = "ORTHO"
cam = bpy.data.objects.new("C", cd); sc.collection.objects.link(cam); sc.camera = cam

lo, hi = R.min(0), R.max(0)
ctr = (lo + hi) / 2; size = float(max(hi - lo)) * 1.15

def shot(suffix, rot, color_type, center, scale):
    cd.ortho_scale = scale
    cam.rotation_euler = rot
    cam.location = (float(center[0]), float(center[1]), float(center[2]))
    bpy.context.view_layer.update()
    d = cam.matrix_world.to_3x3() @ __import__("mathutils").Vector((0, 0, 1.0))
    cam.location = __import__("mathutils").Vector((float(center[0]), float(center[1]), float(center[2]))) + d * 6
    sc.display.shading.color_type = color_type
    sc.render.filepath = os.path.join(out, "%s_%s.png" % (tag, suffix))
    bpy.ops.render.render(write_still=True)
    print("SHOT", sc.render.filepath)

FRONT = (math.pi / 2, 0, 0)
SIDE = (math.pi / 2, 0, math.pi / 2)
shot("front_plain", FRONT, "MATERIAL", ctr, size)
shot("side_heat", SIDE, "VERTEX", ctr, size)
print("DONE", tag)
