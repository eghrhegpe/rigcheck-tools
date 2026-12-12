"""proof_marks.py — 把超线边打成红点再出图（取证：同一机位、同一姿势）

    blender -b x.blend --python proof_marks.py -- --pose DEF-spine.003:70 \
        --part cloth_top --out shots/dir --limit 2.5
"""
import sys
from pathlib import Path
import numpy as np, bpy
from mathutils import Vector
sys.path.insert(0, str(Path(__file__).resolve().parent))
from pose import pose_util
from rigcheck_util import parse_kv_argv

o = parse_kv_argv()
out = Path(o.get("out", "marks")).resolve(); out.mkdir(parents=True, exist_ok=True)
part = o.get("part", "")
limit = float(o.get("limit", 2.5))
pose = o.get("pose") or "DEF-spine.003:70"
arm = max((x for x in bpy.data.objects if x.type == "ARMATURE"), key=lambda a: len(a.data.bones))
meshes = [x for x in bpy.context.scene.objects if x.type == "MESH" and x.data]
name, deg = pose.rsplit(":", 1)
pb = arm.pose.bones[name]; pose_util.mute(pb); pose_util.set_world(pb, "x", float(deg))
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()

pts = []
for m in meshes:
    if part and not m.name.startswith(part): continue
    r = np.array([(m.matrix_world @ v.co)[:] for v in m.data.vertices])
    ev = m.evaluated_get(dg); me = ev.to_mesh()
    p = np.array([(m.matrix_world @ v.co)[:] for v in me.vertices]); ev.to_mesh_clear()
    if len(p) != len(r): continue
    e = np.array([tuple(x.vertices) for x in m.data.edges])
    l0 = np.linalg.norm(r[e[:,0]] - r[e[:,1]], axis=1)
    l1 = np.linalg.norm(p[e[:,0]] - p[e[:,1]], axis=1)
    ok = l0 >= 0.002
    bad = ok & (l1 / np.maximum(l0, 1e-9) > limit) & ((l1 - l0) > 0.010)
    if bad.any(): pts.append(0.5 * (r[e[bad,0]] + r[e[bad,1]]))
P = np.vstack(pts) if pts else np.zeros((0, 3))
print("MARKS", pose, part or "all", "points", len(P))

R = 0.004
verts, faces = [], []
for c in P:
    b = len(verts)
    verts += [tuple(c + np.array(v) * R) for v in ((1,0,0),(-1,0,0),(0,1,0),(0,-1,0),(0,0,1),(0,0,-1))]
    faces += [(b,b+2,b+4),(b,b+4,b+3),(b,b+3,b+5),(b,b+5,b+2),(b+1,b+4,b+2),(b+1,b+3,b+4),(b+1,b+5,b+3),(b+1,b+2,b+5)]
me2 = bpy.data.meshes.new("marks"); me2.from_pydata(verts, [], faces); me2.update()
ob = bpy.data.objects.new("marks", me2); bpy.context.scene.collection.objects.link(ob)
mat = bpy.data.materials.new("mark_red"); mat.use_nodes = True
bsdf = mat.node_tree.nodes.get("Principled BSDF")
if bsdf:
    bsdf.inputs["Base Color"].default_value = (0.75, 0.0, 0.0, 1)
    bsdf.inputs["Emission Strength"].default_value = 0.25
me2.materials.append(mat)

sc = bpy.context.scene; sc.render.engine = "BLENDER_EEVEE"
sc.render.resolution_x = 640; sc.render.resolution_y = 860
sc.world = sc.world or bpy.data.worlds.new("W"); sc.world.use_nodes = True
bg = sc.world.node_tree.nodes.get("Background")
if bg: bg.inputs[0].default_value = (0.92,0.92,0.92,1); bg.inputs[1].default_value = 1.0
co = np.array([(x.matrix_world @ v.co)[:] for x in meshes for v in x.data.vertices])
if part:
    sel = [m for m in meshes if m.name.startswith(part)]
    for m in meshes:
        if m not in sel: m.hide_render = True
    co = np.array([(m.matrix_world @ v.co)[:] for m in sel for v in m.data.vertices])
lo, hi = co.min(0), co.max(0); ctr = (lo+hi)/2; size = max(hi-lo)*1.25
cam_arg = o.get("cam", "")   # "x,y,z,ortho"：固定机位，前后两张必须同框
if cam_arg:
    cx, cy, cz, cs = [float(v) for v in cam_arg.split(",")]
    ctr = np.array([cx, cy, cz]); size = cs
cam_d = bpy.data.cameras.new("C"); cam_d.type = "ORTHO"; cam_d.ortho_scale = size
cam = bpy.data.objects.new("C", cam_d); sc.collection.objects.link(cam); sc.camera = cam
for tag, pos in (("front",(ctr[0]+3*size, ctr[1], ctr[2])), ("q",(ctr[0]+2.2*size, ctr[1]+2.2*size, ctr[2]+.55*size))):
    cam.location = pos
    cam.rotation_euler = (Vector(np.array(ctr)-np.array(pos))).to_track_quat("-Z","Y").to_euler()
    sc.render.filepath = str(out/f"{tag}.png"); bpy.ops.render.render(write_still=True)
pose_util.unmute_all()
