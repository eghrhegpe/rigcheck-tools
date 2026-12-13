"""skirt_edge_heat.py — 把异常边（边长比 >THR）标回模型上，出热力图

    blender -b <baked.blend> --factory-startup -P skirt/skirt_edge_heat.py -- <outdir> <tag> <DEG> [VIEWS=q,front]

顶点色 = 整段动画里该顶点涉及的最大边长比：
    <1.2 灰  1.2–1.5 黄  1.5–2.0 橙  >2.0 红
用 Workbench 的 VERTEX 着色直接渲染，不做材质、不做白名单。
"""
import math
import os
import sys

import addon_utils
import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

argv = sys.argv[sys.argv.index("--") + 1:]
outd, tag, deg = argv[0], argv[1], float(argv[2])
VIEWS = (argv[3] if len(argv) > 3 else "q,front").split(",")
os.makedirs(outd, exist_ok=True)

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
import skirt_pen_fix_lib as L  # noqa: E402

sc = bpy.context.scene
sc.frame_start, sc.frame_end = 1, 60

BIND = {}
EIDX = {}
for ob in L.SKIRT_OBJS:
    BIND[ob.name] = np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices])
    EIDX[ob.name] = np.array([list(e.vertices) for e in ob.data.edges], dtype=np.int64)

vmax = {ob.name: np.ones(len(ob.data.vertices)) for ob in L.SKIRT_OBJS}
edge_peak = {ob.name: np.ones(len(ob.data.edges)) for ob in L.SKIRT_OBJS}

for f in range(1, 61):
    sc.frame_set(f)
    skirt, _ = L.snap()
    for k, ob in enumerate(L.SKIRT_OBJS):
        V = skirt[k]
        e = EIDX[ob.name]
        l0 = np.linalg.norm(BIND[ob.name][e[:, 0]] - BIND[ob.name][e[:, 1]], axis=1)
        l1 = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
        ok = l0 > 1e-6
        r = np.where(ok, l1 / np.maximum(l0, 1e-6), 1.0)
        np.maximum.at(edge_peak[ob.name], np.arange(len(e)), r)
        np.maximum.at(vmax[ob.name], e[:, 0], r)
        np.maximum.at(vmax[ob.name], e[:, 1], r)


def col(r):
    if r >= 2.0:
        return (0.85, 0.08, 0.06, 1.0)
    if r >= 1.5:
        return (0.95, 0.45, 0.05, 1.0)
    if r >= 1.2:
        return (0.95, 0.85, 0.15, 1.0)
    return (0.62, 0.63, 0.66, 1.0)


for ob in L.SKIRT_OBJS:
    if not ob.data.color_attributes:
        ob.data.color_attributes.new(name="ratio", type="BYTE_COLOR", domain="POINT")
    ca = ob.data.color_attributes[0]
    vals = vmax[ob.name]
    for i in range(len(ob.data.vertices)):
        ca.data[i].color = col(float(vals[i]))

n15 = {ob.name: int((edge_peak[ob.name] > 1.5).sum()) for ob in L.SKIRT_OBJS}
print("HEAT edges>1.5 per obj:", n15,
      " max ratio:", {ob.name: round(float(edge_peak[ob.name].max()), 2) for ob in L.SKIRT_OBJS}, flush=True)

sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading
sh.light = "STUDIO"
sh.color_type = os.environ.get("COLOR", "VERTEX")
sh.show_shadows = False
sc.render.film_transparent = True
sc.render.image_settings.file_format = "PNG"
sc.render.image_settings.color_mode = "RGBA"
sc.render.resolution_x, sc.render.resolution_y = 720, 900

arm = L.arm
cam = bpy.data.objects.get("Camera")
if cam is None:
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    sc.collection.objects.link(cam)
sc.camera = cam
cam.data.type = "ORTHO"
cam.data.ortho_scale = 0.75

C = np.array([0.05, 0.0, 0.47])
VIEWDIR = {"front": (1.0, 0.0, 0.0), "q": (0.75, -0.55, 0.15), "side": (0.0, -1.0, 0.0)}
TAG2 = os.environ.get("SUFFIX", "")
for vw in VIEWS:
    d = np.array(VIEWDIR.get(vw, VIEWDIR["q"]), dtype=float)
    d /= np.linalg.norm(d)
    cam.location = C + d * 1.6
    # 看向 C
    import mathutils
    fwd = mathutils.Vector(tuple(-d))
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = fwd.to_track_quat("-Z", "Y")
    for fr in (1, 34):
        sc.frame_set(fr)
        sc.render.filepath = os.path.join(outd, "%s%s_f%02d_%s.png" % (tag, TAG2, fr, vw))
        bpy.ops.render.render(write_still=True)
        print("HEAT_RENDER", sc.render.filepath, flush=True)
