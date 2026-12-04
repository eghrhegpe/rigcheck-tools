"""frame_worst.py — 指定动作帧，报最坏的边及其两端骨

    blender -b x.blend --python frame_worst.py -- --action Idle --frame 1 --top 6
"""
import sys

import bpy
import numpy as np

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from riglib import bind_action, edge_lengths  # noqa: E402  （edge_lengths：探针规范实现）


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from rigcheck_util import edge_delta_mm, parse_kv_argv as opts, gate_mm  # noqa: E402  （R9-F2：CLI 解析唯一实现）


o = opts()
act_name = o.get("action", "Idle")
frame = int(o.get("frame", 1))
top = int(o.get("top", 6))

# R38-F18：裸 next() 在空场景/纯骨架件上抛 StopIteration（bpy -b 下是裸 traceback），
# 对齐兄弟探针：找不到就明说缺什么、以错误码退出。
arm = next((ob for ob in bpy.data.objects if ob.type == "ARMATURE"), None)
ob = next((ob for ob in bpy.data.objects if ob.type == "MESH" and len(ob.data.vertices) > 1000), None)
if arm is None:
    print("没有 ARMATURE 对象——frame_worst 要绑好骨架的件，别喂骨架/空场景")
    sys.exit(2)
if ob is None:
    print("没有 >1000 顶点的 MESH 对象——frame_worst 量的是网格边长，纯骨架件没有")
    sys.exit(2)
me = ob.data
co = np.empty(len(me.vertices) * 3)
me.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
ed = np.empty(len(me.edges) * 2, dtype=np.int32)
me.edges.foreach_get("vertices", ed)
ed = ed.reshape(-1, 2)
rest_len = edge_lengths(co, ed)
# R38-F3：超线判据 = 身高 × 0.9%（rigcheck_util.gate_mm 单源），不再硬编码 9mm。
# 旧 9mm 在 1.6m 角色上把 9~14.4mm 的边全漏判（超线边数低估 ~1.6×）。
height = float(co[:, 2].max() - co[:, 2].min())
gate = gate_mm(height)

names = [g.name for g in ob.vertex_groups]
dom = np.full(len(me.vertices), -1, dtype=np.int32)
for v in me.vertices:
    best, bw = -1, 0.0
    for g in v.groups:
        if g.weight > bw:
            best, bw = g.group, g.weight
    dom[v.index] = best

act = bpy.data.actions[act_name]
bind_action(arm, act)
bpy.context.scene.frame_set(frame)
dg = bpy.context.evaluated_depsgraph_get()
pos = np.array([ob.matrix_world @ v.co for v in ob.evaluated_get(dg).data.vertices])
ln = edge_lengths(pos, ed)
# R38-F15：绝对增量（拉伸与压缩都计正）。带符号口径下压缩边 delta<0，既进不了
# WORST_EDGES 排序也不计入 over_gate —— 压缩型撕裂整类看不见；口径单源 edge_delta_mm。
delta = edge_delta_mm(ln, rest_len)

print(f"ACTION {act.name} frame={frame}  channels:")
for fc in act.fcurves:
    kp = fc.keyframe_points
    vals = [round(k.co[1], 4) for k in kp[:3]]
    print(f"  {fc.data_path}[{fc.array_index}] keys={len(kp)} first={vals}")
print("POSE:")
for pb in arm.pose.bones:
    q = pb.matrix_basis
    if any(abs(q[i][j] - (1.0 if i == j else 0.0)) > 1e-4 for i in range(4) for j in range(4)):
        print(f"  {pb.name:14} loc={tuple(round(x,4) for x in pb.location)} "
              f"rot={tuple(round(x,4) for x in pb.rotation_euler)} scale={tuple(round(x,4) for x in pb.scale)}")
order = np.argsort(-delta)[:top]
print(f"WORST_EDGES over_gate={int((delta > gate).sum())}  gate={gate:.1f}mm  "
      f"height={height:.3f}m  排序=|Δ|（含压缩，看 len 列判方向）")
for i in order:
    a, b = ed[i]
    pa, pb_ = co[a], co[b]
    print(f"  |d|={delta[i]:8.2f}mm len {rest_len[i]*1000:6.2f}→{ln[i]*1000:8.2f}  "
          f"mid=({(pa[0]+pb_[0])/2:+.3f},{(pa[1]+pb_[1])/2:+.3f},{(pa[2]+pb_[2])/2:+.3f})  "
          f"gA={names[dom[a]] if dom[a]>=0 else None} gB={names[dom[b]] if dom[b]>=0 else None}")
