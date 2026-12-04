"""frame_worst.py — 指定动作帧，报最坏的边及其两端骨

    blender -b x.blend --python frame_worst.py -- --action Idle --frame 1 --top 6

R38-F22 口径对齐（与 anim_probe / worst_edges / probe_deform 同族，此前是漏网的那支）：
- 动作编排走 `riglib.solo_action`：NLA 动作只留所在 track、其余静音；非 NLA 动作**静音全部
  track** 再 bind（`docs/115`：芦花 afraid_retarget 被 walk 顶成 337.70mm 假数）。旧实现只有
  `bind_action + frame_set`，交付资产把动作挂在 NLA 轨（glTF 导出器的常规形态）时读到的是
  **叠加姿态**，最坏边定位指错位置。
- 摆姿前 `clear_pose(keep_mode=True)`：四元数骨架强设欧拉会让 rotation_quaternion 通道失效。
- 骨架/网格用 `riglib.pick_armature` + `mesh_children`（旧版 `next()` 自挑，多网格资产随机量一个）。
- 开量前 `neutralize_double_deform`（旧版不中和，双重形变资产读数翻倍）。
- rest 边长在 **clear_pose 之后**取（旧版取打开文件时的姿态：.blend 存的是摆好的姿势时，
  「rest_len」根本不是 rest）。
- 坐标一律世界系（旧版拿 mesh 局部 `co` 当世界用，带缩放/旋转的件上边长与高度全偏）。
"""
import sys

import bpy
import numpy as np

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from riglib import (clear_pose, edge_lengths, iter_fcurves, mesh_children,  # noqa: E402
                    nla_action_map, neutralize_double_deform, pick_armature, solo_action)
from rigcheck_util import edge_delta_mm, parse_kv_argv as opts, gate_mm  # noqa: E402


def _world_co(ob, dg):
    """evaluated mesh 的世界坐标顶点（numpy Nx3）——同 worst_edges._world_co。"""
    eo = ob.evaluated_get(dg)
    me = eo.to_mesh()
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    eo.to_mesh_clear()
    co = co.reshape(-1, 3)
    mw = np.array(ob.matrix_world, dtype=np.float64)
    return co @ mw[:3, :3].T + mw[:3, 3]


def main(argv=None):
    o = opts()
    act_name = o.get("action", "Idle")
    frame = int(o.get("frame", 1))
    top = int(o.get("top", 6))

    # R38-F18：裸 next() 在空场景/纯骨架件上抛 StopIteration（bpy -b 下是裸 traceback）。
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH——frame_worst 要绑好骨架的件，别喂骨架/空场景")
        return 2
    meshes = mesh_children(arm)
    # 量网格不比量骨架小件：>1000 顶点才算「角色主体」，纯骨架件/道具不算
    body = [ob for ob in meshes if len(ob.data.vertices) > 1000]
    if not body:
        print(f"没有 >1000 顶点的绑定网格（{arm.name} 的 mesh_children="
              f"{[ob.name for ob in meshes]}）——frame_worst 量的是网格边长")
        return 2
    ob = max(body, key=lambda x: len(x.data.vertices))
    if len(body) > 1:
        print(f"NOTE 多网格资产只量最大的一件：{ob.name}="
              f"{len(ob.data.vertices)} 顶点（全部候选 {[o2.name for o2 in body]}）")

    # 双重形变中和：与 probe_deform / worst_edges 同款，否则读数按 1.85 倍虚高（丛雨实测）
    fixed = neutralize_double_deform(meshes)
    if fixed:
        print(f"DOUBLE_DEFORM 已中和: {', '.join(fixed)}")

    me = ob.data
    ed = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", ed)
    ed = ed.reshape(-1, 2)
    names = [g.name for g in ob.vertex_groups]
    dom = np.full(len(me.vertices), -1, dtype=np.int32)
    for v in me.vertices:
        best, bw = -1, 0.0
        for g in v.groups:
            if g.weight > bw:
                best, bw = g.group, g.weight
        dom[v.index] = best

    # rest 边长必须在 rest 姿态下取：打开 .blend 时骨骼可能停在摆好的姿势上
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    rest_co = _world_co(ob, dg)
    rest_len = edge_lengths(rest_co, ed)

    # 门槛用「资产身高」（全部绑定网格的联合包围盒），与 probe_deform / worst_edges 同口径；
    # 只拿单件包围盒在分件资产上会把 gate 压小（漏判超线）。
    lo = np.full(3, np.inf)
    hi = np.full(3, -np.inf)
    for ob2 in meshes:
        w = _world_co(ob2, dg)
        lo = np.minimum(lo, w.min(axis=0))
        hi = np.maximum(hi, w.max(axis=0))
    height = float(hi[2] - lo[2])
    gate = gate_mm(height)

    act = bpy.data.actions.get(act_name)
    if act is None:
        print(f"ACTION_NOT_FOUND {act_name}（现有 {[a.name for a in bpy.data.actions]}）")
        return 2
    # R38-F22：NLA 静音编排与 anim_probe 同源。旧版只 bind_action + frame_set，
    # 交付资产的动作挂在 NLA 轨时读到的是叠加姿态（不是该动作该帧）。
    nla_map = nla_action_map(arm)
    in_nla, slot = solo_action(arm, act, nla_map)
    if not in_nla and slot is None and getattr(act, "slots", None) and len(act.slots) > 1:
        print(f"SKIP {act.name}: 动作 slot 不属于骨架 {arm.name}（多 slot 且无一匹配）")
        return 2
    bpy.context.scene.frame_set(frame)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    pos = _world_co(ob, dg)
    ln = edge_lengths(pos, ed)
    # R38-F15：绝对增量（拉伸与压缩都计正）。带符号口径下压缩边 delta<0，既进不了
    # WORST_EDGES 排序也不计入 over_gate —— 压缩型撕裂整类看不见；口径单源 edge_delta_mm。
    delta = edge_delta_mm(ln, rest_len)

    print(f"ACTION {act.name} frame={frame}  通道={'NLA:' + str(nla_map.get(act.name)) if in_nla else 'action'}"
          f"  mesh={ob.name}")
    # Blender 5.x：Action 没有 .fcurves（分层槽位动作），遍历一律走 riglib.iter_fcurves
    for fc in iter_fcurves(act):
        kp = fc.keyframe_points
        vals = [round(k.co[1], 4) for k in kp[:3]]
        print(f"  {fc.data_path}[{fc.array_index}] keys={len(kp)} first={vals}")

    print("POSE:")
    for pb in arm.pose.bones:
        q = pb.matrix_basis
        if any(abs(q[i][j] - (1.0 if i == j else 0.0)) > 1e-4 for i in range(4) for j in range(4)):
            print(f"  {pb.name:14} loc={tuple(round(x, 4) for x in pb.location)} "
                  f"rot={tuple(round(x, 4) for x in pb.rotation_euler)} "
                  f"scale={tuple(round(x, 4) for x in pb.scale)}")

    order = np.argsort(-delta)[:top]
    print(f"WORST_EDGES over_gate={int((delta > gate).sum())}  gate={gate:.1f}mm  "
          f"height={height:.3f}m  排序=|Δ|（含压缩，看 len 列判方向）")
    for i in order:
        a, b = ed[i]
        pa, pb_ = pos[a], pos[b]
        print(f"  |d|={delta[i]:8.2f}mm len {rest_len[i]*1000:6.2f}→{ln[i]*1000:8.2f}  "
              f"mid=({(pa[0]+pb_[0])/2:+.3f},{(pa[1]+pb_[1])/2:+.3f},{(pa[2]+pb_[2])/2:+.3f})  "
              f"gA={names[dom[a]] if dom[a] >= 0 else None} gB={names[dom[b]] if dom[b] >= 0 else None}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
