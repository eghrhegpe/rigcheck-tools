"""参照件（Tripo 自带骨）同姿态渲染：证明"袖子塌"是几何/权重问题还是模型本身。"""
import bpy, sys, os, math
import numpy as np
from mathutils import Matrix, Vector, Quaternion

argv = sys.argv[sys.argv.index("--") + 1:]
src, outdir = argv[0], argv[1]
os.makedirs(outdir, exist_ok=True)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
print("REF bones", len(rig.data.bones))
print("REF names", [b.name for b in rig.data.bones][:20])
# 世界包围盒
pts = []
for m in meshes:
    mw = m.matrix_world
    pts += [[*(mw @ v.co)][:3] for v in m.data.vertices]
P = np.array(pts); span = P.max(0) - P.min(0)
up = int(np.argmax(span)); rest = [i for i in range(3) if i != up]
lat = rest[int(np.argmax([span[i] for i in rest]))]; dep = [i for i in range(3) if i not in (up, lat)][0]
H = float(span[up]); lo = float(P[:, up].min()); print("REF H", round(H, 4), "up", up, "lat", lat, "dep", dep)

def render(tag, top_extra=0.0):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"; sc.display.shading.color_type = "SINGLE"
    sc.display.shading.single_color = (0.78, 0.78, 0.80)
    sc.render.resolution_x, sc.render.resolution_y = 760, 560
    cd = bpy.data.cameras.new("C" + tag); cd.type = "ORTHO"
    cam = bpy.data.objects.new("C" + tag, cd); sc.collection.objects.link(cam); sc.camera = cam
    top = float(P[:, up].max()) + top_extra
    c = [(float(P[:, i].max()) + float(P[:, i].min())) / 2 for i in range(3)]
    c[up] = (top + lo) / 2
    c0 = Vector(c)
    cd.ortho_scale = max(float(span[lat]) * 1.15, (top - lo) * (760.0 / 560.0) * 1.15)
    ax = Vector((0, 0, 0)); ax[dep] = 1
    cam.location = c0 + ax * 3
    cam.rotation_mode = "QUATERNION"; cam.rotation_quaternion = ax.to_track_quat("Z", "Y")
    sc.render.filepath = os.path.join(outdir, "ref_%s.png" % tag)
    bpy.ops.render.render(write_still=True)

render("rest")
# 找上臂骨
cand = [b.name for b in rig.data.bones if any(k in b.name.lower() for k in ("upper_arm", "upperarm", "shoulder", "arm"))]
print("REF arm candidates", cand)
for n in cand:
    if "upper" in n.lower() or "arm" in n.lower():
        pb = rig.pose.bones[n]
        Mr = pb.bone.matrix_local.to_3x3()
        sgn = 1 if n.endswith(("L", ".L", "_L", "left")) else -1
        R = Matrix.Rotation(math.radians(60 * sgn), 4, "XYZ"[dep])
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (Mr.inverted() @ R.to_3x3() @ Mr).to_quaternion()
bpy.context.view_layer.update()
P2 = []
for m in meshes:
    ev = m.evaluated_get(bpy.context.evaluated_depsgraph_get()); t = ev.to_mesh()
    mw = m.matrix_world
    P2 += [[*(mw @ v.co)][:3] for v in t.vertices]; ev.to_mesh_clear()
P2 = np.array(P2)
print("REF up60 top", round(float(P2[:, up].max()), 3), "vs rest", round(float(P[:, up].max()), 3),
      "maxdisp", round(float(np.linalg.norm(P2 - P, axis=1).max()) * 1000, 1), "mm")
render("up60", top_extra=max(0.0, float(P2[:, up].max()) - float(P[:, up].max())))
print("REF_DONE")
