"""手区「区域定义」可视化：旧包围盒 vs 最近骨核心区，两套选区在几何上的差别一眼可辨。

颜色（顶点色，Workbench 平面光照）：
  绿  核心区内、本链质量 ≥0.8   —— 正常跟手
  黄  核心区内、0.5~0.8         —— 过渡
  红  核心区内、<0.5            —— 假死/弱区（门禁要抓的目标）
  蓝  旧包围盒内、但不在核心区  —— 被「最近骨归属」排除的几何（多为腿/躯干贴身）
  灰  其余

核心区 = 顶点到本侧手骨段距离 ≤25mm 且 手骨是它最近的骨（最近骨归属）。
用法： blender -b --factory-startup --python hand_viz.py -- <blend> <out_prefix> <side>
"""
import os
import sys
import math
import bpy
import numpy as np

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import foreign_weight_probe as fp

args = sys.argv[sys.argv.index("--") + 1:]
path, prefix, SIDE = args[0], args[1], (args[2] if len(args) > 2 else "L")
CORE_R = 25.0

bpy.ops.wm.open_mainfile(filepath=path)
rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
            and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)],
           key=lambda o: len(o.data.vertices))
fp.mute_actions(rig)
mw = np.array(mesh.matrix_world)
rest_v = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]
gn = [g.name for g in mesh.vertex_groups]

hand_segs, other_segs = [], []
for b in rig.data.bones:
    a = np.array(rig.matrix_world @ b.head_local)
    t = np.array(rig.matrix_world @ b.tail_local)
    if fp.side_of(b.name) == SIDE and any(fp.basename(b.name).startswith(h) for h in fp.HAND_BOX):
        hand_segs.append((a, t))
    elif b.use_deform:
        other_segs.append((a, t))


def dmin(p, segs):
    best = 1e9
    for a, b in segs:
        ab = b - a
        tt = max(0.0, min(1.0, np.dot(p - a, ab) / max(np.dot(ab, ab), 1e-9)))
        best = min(best, np.linalg.norm(p - (a + tt * ab)))
    return best * 1000.0


pts = np.array([x for s in hand_segs for x in s])
lo, hi = pts.min(0), pts.max(0)
pad = 0.25 * (hi - lo)
lo, hi = lo - pad, hi + pad

state = {}
core_idx = []
for i in range(len(mesh.data.vertices)):
    in_box = not (np.any(rest_v[i] < lo) or np.any(rest_v[i] > hi))
    if not in_box:
        continue
    dh = dmin(rest_v[i], hand_segs)
    do = min((dmin(rest_v[i], [s]) for s in other_segs), default=1e9)
    core = dh <= do and dh <= CORE_R
    gs = [(gn[g.group], g.weight) for g in mesh.data.vertices[i].groups if g.weight > 1e-4]
    ch = sum(w for n, w in gs if fp.is_local(n, SIDE, "hand"))
    state[i] = (core, ch)
    if core:
        core_idx.append(i)

core_n = sum(1 for v in state.values() if v[0])
core_low = sum(1 for v in state.values() if v[0] and v[1] < 0.5)
print("VIZ %s %s box=%d core=%d core_low=%d (%.1f%%) excluded=%d"
      % (os.path.basename(path), SIDE, len(state), core_n, core_low,
         100.0 * core_low / max(core_n, 1), len(state) - core_n))

ca_name = "regionviz"
if mesh.data.color_attributes.get(ca_name):
    mesh.data.color_attributes.remove(mesh.data.color_attributes[ca_name])
ca = mesh.data.color_attributes.new(name=ca_name, type='FLOAT_COLOR', domain='POINT')
for i in range(len(mesh.data.vertices)):
    if i not in state:
        c = (0.62, 0.62, 0.62)
    else:
        core, ch = state[i]
        if not core:
            c = (0.10, 0.30, 0.92)
        elif ch >= 0.8:
            c = (0.12, 0.62, 0.22)
        elif ch >= 0.5:
            c = (0.95, 0.78, 0.10)
        else:
            c = (0.92, 0.10, 0.10)
    ca.data[i].color = (c[0], c[1], c[2], 1.0)

sc = bpy.context.scene
sc.render.engine = 'BLENDER_WORKBENCH'
sh = sc.display.shading
sh.light = 'FLAT'
sh.color_type = 'VERTEX'
sh.show_shadows = False
sh.show_cavity = False
sh.background_type = 'VIEWPORT'
sh.background_color = (1, 1, 1)
sc.render.resolution_x = 900
sc.render.resolution_y = 900
sc.view_settings.view_transform = 'Standard'
mesh.data.color_attributes.active_color_index = mesh.data.color_attributes.find(ca_name)

cam_data = bpy.data.cameras.new("vzc")
cam_data.type = 'ORTHO'
cam = bpy.data.objects.new("vzc", cam_data)
sc.collection.objects.link(cam)
sc.camera = cam
if os.environ.get("CORE_FRAME") == "1" and core_idx:
    cv = np.array([rest_v[i] for i in core_idx])
    lo2, hi2 = cv.min(0), cv.max(0)
    c = (lo2 + hi2) / 2.0
    size = hi2 - lo2
else:
    c = (lo + hi) / 2.0
    size = hi - lo
for tag, loc, rot, scale in (
        ("front", (c[0], c[1] - 2.0, c[2]), (math.pi / 2, 0, 0), max(size[0], size[2]) * 1.15),
        ("side", (c[0] - 2.0, c[1], c[2]), (math.pi / 2, 0, -math.pi / 2), max(size[1], size[2]) * 1.15),
        ("top", (c[0], c[1], c[2] + 2.0), (0, 0, 0), max(size[0], size[1]) * 1.15)):
    cam.location = loc
    cam.rotation_euler = rot
    cam_data.ortho_scale = float(scale)
    sc.render.filepath = "%s_%s.png" % (prefix, tag)
    bpy.ops.render.render(write_still=True)
print("DONE", prefix)
