"""frame_heat.py — 指定动作帧的「边长伸长」热力证据图（逐顶点色 = 相邻边最大伸长 mm）

    blender -b x.blend -P _rigcheck/frame_heat.py -- --action walk_cycle --frame 12 \
        --tag walk12 --out shots/heat [--only .016] [--zoom 0.26] [--extra x,y,z]

为什么不用 frame_worst 的读数直接画图：
1) frame_worst 只量「>1000 顶点里最大的那一件」（62 件分件资产会漏掉真正的坏件）；
2) frame_worst 报的是位移差派生的 edge_delta，与「边长伸长」不是同一个量；
3) 交付 blend 里带 WGT-* 骨架小件，直接渲图会当漂浮碎块出来，这里按前缀滤掉。

动作编排与 frame_worst 同源（solo_action + clear_pose + neutralize_double_deform），
读数才和 gate 可比。视角用轴对齐正交相机（本资产 FRONT_DIR 自动判会反，见 u2-bind-core.md）。
量程 fixed 0..15mm：0 深蓝 / 6mm 青 / 9mm 绿 / 12mm 黄 / 15mm 红。
"""
"""walk_cycle 第 N 帧的边拉伸热力证据图（逐顶点色 = 相邻边最大伸长 mm）。"""
import sys, os, math
import bpy, numpy as np

argv = _argv()
def kv(a, k, d=None):
    for i, x in enumerate(a):
        if x == "--" + k and i + 1 < len(a):
            return a[i + 1]
        if x == "--" + k and d is None:
            return True
    return d

action = kv(argv, "action", "walk_cycle")
frame = int(kv(argv, "frame", "12"))
out = kv(argv, "out", "/tmp/heat")
os.makedirs(out, exist_ok=True)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from riglib import pick_armature, solo_action, nla_action_map, clear_pose, neutralize_double_deform, mesh_children
from core.mesh_scan import mesh_edges  # noqa: E402

arm = pick_armature()
clear_pose(arm, keep_mode=True)
neutralize_double_deform([o for o in bpy.context.scene.objects if o.type=='MESH'])
act = bpy.data.actions[action]
if arm.animation_data is None:
    arm.animation_data_create()
nm = nla_action_map(arm)
solo_action(arm, act, nm)
bpy.context.scene.frame_set(frame)
bpy.context.view_layer.update()

dg = bpy.context.evaluated_depsgraph_get()
meshes = [o for o in bpy.context.scene.objects if o.type == "MESH" and o.data and not o.name.startswith("WGT-")]
only = kv(argv, "only", "")
if only:
    for o in meshes:
        if only not in o.name:
            o.hide_render = True
    meshes = [o for o in meshes if only in o.name]

rest, posed, edges_all = [], [], []
E, EL = [], []
Rpre = 0
for o in meshes:
    me = o.data
    r = np.array([v.co[:] for v in me.vertices]) @ np.array(o.matrix_world.to_3x3()).T + np.array(o.matrix_world.translation)
    ev = o.evaluated_get(dg)
    p = np.array([v.co[:] for v in ev.data.vertices]) @ np.array(o.matrix_world.to_3x3()).T + np.array(o.matrix_world.translation)
    e = mesh_edges(me)
    d = p[e[:, 0]] - p[e[:, 1]]; d0 = r[e[:, 0]] - r[e[:, 1]]
    el = (np.linalg.norm(d, axis=1) - np.linalg.norm(d0, axis=1)) * 1000.0
    vheat = np.zeros(len(me.vertices))
    np.maximum.at(vheat, e[:, 0], el); np.maximum.at(vheat, e[:, 1], el)
    attr = me.color_attributes.get("heat") or me.color_attributes.new("heat", "FLOAT_COLOR", "POINT")
    vh = np.clip(vheat, 0, 15.0)
    t = vh / 15.0
    col = np.zeros((len(me.vertices), 4)); col[:, 3] = 1
    stops = [0.0, 0.2, 0.4, 0.55, 0.7, 0.85, 1.0]
    rgb = np.stack([np.interp(t, stops, [0.10, 0.10, 0.10, 0.30, 0.95, 1.00, 1.00]),
                    np.interp(t, stops, [0.14, 0.35, 0.75, 0.95, 0.90, 0.45, 0.05]),
                    np.interp(t, stops, [0.30, 0.85, 0.55, 0.10, 0.05, 0.05, 0.05])], 1)
    col[:, :3] = rgb ** 2.2
    attr.data.foreach_set("color", col.ravel())
    rest.append(r); posed.append(p)
    E.append(e + Rpre); EL.append(el)
    Rpre += len(me.vertices)
    mid = (p[e[:, 0]] + p[e[:, 1]]) / 2
    part = np.full(len(el), len(edges_all))
    edges_all.append(np.c_[el, mid, part])
    # 记录本件最大伸长
    print(f"HEAT {o.name}: max_el={el.max():.2f}mm p999={np.percentile(el, 99.9):.2f}")

R = np.concatenate(rest); P = np.concatenate(posed)
EA = np.concatenate(edges_all)
name_map = {i: o.name for i, o in enumerate(meshes)}
order = np.argsort(-EA[:, 0])[:10]
for k in order:
    print("TOPE %.2fmm part=%s mid=(%.3f,%.3f,%.3f)" % (EA[k, 0], name_map[int(EA[k, 4])], EA[k, 1], EA[k, 2], EA[k, 3]))
worst_mid = (EA[order[0], 1], EA[order[0], 2], EA[order[0], 3])
print("WORST_MID %.4f %.4f %.4f" % worst_mid)
import numpy as _np
EE = _np.concatenate(E); LL = _np.concatenate(EL)
_np.savez(os.path.join(out, "verts.npz"), rest=R, posed=P, ea=EA, edges=EE, elen=LL)
lo, hi = R.min(0), R.max(0)
ctr = (lo + hi) / 2; size = float(max(hi - lo))

sc = bpy.context.scene
sc.render.engine = "BLENDER_WORKBENCH"
sc.display.shading.light = "FLAT"
sc.display.shading.color_type = "VERTEX"
sc.display.shading.show_cavity = False
sc.display.shading.background_type = "VIEWPORT"
sc.display.shading.background_color = (0.10, 0.11, 0.13)
sc.view_settings.view_transform = "Standard"
sc.view_settings.look = "None"
sc.display.shading.show_object_outline = True
sc.display.shading.object_outline_color = (0.02, 0.02, 0.02)
sc.render.film_transparent = False
sc.render.image_settings.file_format = "PNG"
sc.render.resolution_x = 1000; sc.render.resolution_y = 1000
bg = sc.world or bpy.data.worlds.new("W")
bg.use_nodes = True
nt = bg.node_tree.nodes.get("Background")
if nt: nt.inputs[0].default_value = (0.97, 0.97, 0.97, 1)

cd = bpy.data.cameras.new("C"); cd.type = "ORTHO"
cam = bpy.data.objects.new("C", cd); sc.collection.objects.link(cam); sc.camera = cam

from mathutils import Vector

def shot(tag, center, scale, rot, dist=6.0):
    cd.ortho_scale = scale
    cam.rotation_euler = rot
    cam.location = (float(center[0]), float(center[1]), float(center[2]))
    bpy.context.view_layer.update()
    d = cam.matrix_world.to_3x3() @ Vector((0, 0, 1.0))
    loc = Vector((float(center[0]), float(center[1]), float(center[2]))) + d * dist
    cam.location = loc
    sc.render.filepath = os.path.join(out, tag + ".png")
    bpy.ops.render.render(write_still=True)
    print("SHOT", sc.render.filepath)

tagp = kv(argv, "tag", "walk12")
FRONT = (math.pi / 2, 0, 0)      # 相机在 -Y，看 +Y
SIDE = (math.pi / 2, 0, math.pi / 2)  # 相机在 +X，看 -X
Q = None

# 全身两视角
shot(tagp + "_full_front(-Y)", (ctr[0], ctr[1], ctr[2]), size * 1.10, FRONT)
shot(tagp + "_full_side(+X)", (ctr[0], ctr[1], ctr[2]), size * 1.10, SIDE)
# 腰部特写：最坏边 mid=(0.074,0.049,0.671)
tagp = kv(argv, "tag", "walk12")
shot(tagp + "_worst_front(-Y)", worst_mid, float(kv(argv, "zoom", "0.26")), FRONT)
shot(tagp + "_worst_side(+X)", worst_mid, float(kv(argv, "zoom", "0.26")), SIDE)
if kv(argv, "extra", ""):
    ex = [float(x) for x in kv(argv, "extra").split(",")]
    shot(tagp + "_extra1_front(-Y)", ex[:3], float(kv(argv, "zoom", "0.26")), FRONT)
    shot(tagp + "_extra1_side(+X)", ex[:3], float(kv(argv, "zoom", "0.26")), SIDE)
print("DONE")
