# 摘自 rigcheck-binding/千恋万花-朝武芳乃/绑定过程石山/edge_weights.py（绑定区清空，2026-12-10 抽入工具仓）
"""看某条超线边两端的**权重构成**：是硬跳变还是梯度？

用法：blender -b --python edge_weights.py -- <blend> <action> <frame> [n]
"""
import bpy
import sys
import numpy as np

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import riglib

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
BLEND, ACT, FR = argv[0], argv[1], int(argv[2])
N = int(argv[3]) if len(argv) > 3 else 12

bpy.ops.wm.open_mainfile(filepath=BLEND)
arm = next(o for o in bpy.data.objects
            if o.type == "ARMATURE" and any(b.name.startswith("DEF-") for b in o.data.bones))
meshes = [o for o in bpy.data.objects if o.type == "MESH" and any(
    m.type == "ARMATURE" and m.object == arm for m in o.modifiers)]
riglib.neutralize_double_deform(meshes)

nla_map = {}
for t in getattr(arm.animation_data, "nla_tracks", []) or []:
    for st in t.strips:
        if st.action is not None:
            nla_map[st.action.name] = t.name
riglib.clear_pose(arm, keep_mode=True)
arm.animation_data.action = None
for t in arm.animation_data.nla_tracks:
    t.mute = (t.name != nla_map.get(ACT, t.name))
bpy.context.scene.frame_set(FR)
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()

for ob in meshes:
    co = np.empty(len(ob.data.vertices) * 3)
    ob.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    ed = np.empty(len(ob.data.edges) * 2, dtype=np.int32)
    ob.data.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    mw = np.array(ob.matrix_world)
    rest = np.linalg.norm((co[ed[:, 0]] - co[ed[:, 1]]) @ mw[:3, :3].T, axis=1)
    ev = ob.evaluated_get(dg).data
    pos = np.empty(len(ev.vertices) * 3)
    ev.vertices.foreach_get("co", pos)
    pos = pos.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]
    delta = (np.linalg.norm(pos[ed[:, 0]] - pos[ed[:, 1]], axis=1) - rest) * 1000.0
    order = np.argsort(-delta)
    print(f"MESH {ob.name}  gate-ish")
    for i in order[:N]:
        v0, v1 = ed[i]
        w0 = {ob.vertex_groups[g.group].name: round(g.weight, 3)
              for g in ob.data.vertices[v0].groups if g.weight > 0.02}
        w1 = {ob.vertex_groups[g.group].name: round(g.weight, 3)
              for g in ob.data.vertices[v1].groups if g.weight > 0.02}
        mid = (pos[v0] + pos[v1]) * 0.5
        print(f"  {delta[i]:7.2f}mm  pos=({mid[0]:+.3f},{mid[1]:+.3f},{mid[2]:+.3f})")
        print(f"      v0 {w0}")
        print(f"      v1 {w1}")
