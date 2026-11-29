"""anim_probe.py — 按文件里真实动作逐帧量形变（比合成姿态更接近交付现实）

    blender -b asset.blend --python anim_probe.py -- --out anim.json [--step 4] [--height-pct 0.9]

和 probe_deform.py 保持三条同源口径：
  - 身高取「所有绑到该骨架的网格」联合包围盒的 Z 跨度，不是随手挑一个网格
  - gate = 身高 × 0.9%，与 probe_deform 同一条线，两处不许各算一套阈值
  - 换动作走 riglib.bind_action（绑定 slot），否则旧动作的曲线继续驱动，数字全是假的
"""
import json
import os
import sys
from datetime import datetime

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import (bind_action, clear_pose, mesh_children, neutralize_double_deform,  # noqa: E402
                    pick_armature, rest_arrays, xform)


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）


def main():
    o = opts()
    out = o.get("out", "anim_probe.json")
    step = int(o.get("step", 4))
    pct = float(o.get("height-pct", 0.9))

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    parts, lo, hi = [], np.full(3, np.inf), np.full(3, -np.inf)
    meshes = mesh_children(arm)
    # 双重形变（parent_type=ARMATURE + 修改器）会让动作帧的读数凭空翻倍，先中和。
    fixed = neutralize_double_deform(meshes)
    if fixed:
        print(f"DOUBLE_DEFORM 已中和: {', '.join(fixed)}")
    for ob in meshes:
        co, ed = rest_arrays(ob)
        wco = xform(ob.matrix_world, co)
        lo = np.minimum(lo, wco.min(axis=0))
        hi = np.maximum(hi, wco.max(axis=0))
        rest = np.linalg.norm(co[ed[:, 0]] - co[ed[:, 1]], axis=1)
        parts.append(dict(ob=ob, ed=ed, rest=rest))

    height = float(hi[2] - lo[2])
    gate = max(1.0, height * 1000.0 * pct / 100.0)
    acts = list(bpy.data.actions)
    print(f"ASSET {arm.name} height={height:.3f}m gate={gate:.1f}mm "
          f"meshes={[p['ob'].name for p in parts]} actions={[a.name for a in acts]}")

    res = []
    edge_summary = []   # 每动作一条：逐边跨帧最坏增量的汇总（真值主判据，docs/123）
    # 动作可能挂在 NLA track（glTF 导出器要求，见芳乃 anim_roundtrip）而非 current action。
    # 分层动作下 ad.action 与 NLA strip 双引用同一 action 会互相不驱动，所以优先按 NLA 走。
    # 存 track **名字**而不是对象：bpy 集合每次遍历都新建 wrapper，`t is ref` 恒 False，
    # 按身份比较会把所有 track 都静音 → 动作全不驱动、整表读 0.00mm（2026-11-28 小春实测）。
    nla_map = {}   # action name -> track name
    for t in getattr(arm.animation_data, "nla_tracks", []) or []:
        for st in t.strips:
            if st.action is not None:
                nla_map[st.action.name] = t.name

    for act in acts:
        clear_pose(arm, keep_mode=True)   # 四元数动画不能强设 XYZ，否则 rotation_quaternion 通道失效
        in_nla = act.name in nla_map
        if in_nla:
            # 只留这一条 track 有效，其余静音；清 current action 避免双绑定
            arm.animation_data.action = None
            for t in arm.animation_data.nla_tracks:
                t.mute = (t.name != nla_map[act.name])
        else:
            # 非 NLA 动作也要静音全部 track，否则交付动作持续驱动污染读数
            # （2026-11-29 芦花重定向试验实测：afraid_retarget 被 walk 顶成 337.70mm 假数，docs/115）
            for t in arm.animation_data.nla_tracks:
                t.mute = True
            _, slot = bind_action(arm, act)
            if act.slots and slot is None and len(act.slots) > 1:
                print(f"  ACTION {act.name:<18} 跳过：没有属于骨架 {arm.name} 的 slot")
                continue
        f0, f1 = (int(round(x)) for x in act.frame_range)
        frames = list(range(f0, f1 + 1, step))
        worst = (0.0, None, 0)
        # 逐边跨帧最坏增量（真值主判据）：每条边在整段动作里的最坏拉伸/压缩
        worst_edge_delta = np.zeros(sum(len(p["rest"]) for p in parts), dtype=np.float64)
        edge_offset = 0
        edge_slices = []
        for p in parts:
            edge_slices.append(slice(edge_offset, edge_offset + len(p["rest"])))
            edge_offset += len(p["rest"])
        for f in frames:
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()   # 5.2 後台模式 frame_set 不自动刷 depsgraph，缺了会冻结在打开时的那一帧
            dg = bpy.context.evaluated_depsgraph_get()
            mx, over = 0.0, 0
            for i, p in enumerate(parts):
                ev = p["ob"].evaluated_get(dg).data
                pos = np.empty(len(ev.vertices) * 3)
                ev.vertices.foreach_get("co", pos)
                pos = xform(p["ob"].matrix_world, pos.reshape(-1, 3))
                ln = np.linalg.norm(pos[p["ed"][:, 0]] - pos[p["ed"][:, 1]], axis=1)
                delta = (ln - p["rest"]) * 1000.0
                mx = max(mx, float(delta.max()))
                over += int((delta > gate).sum())
                sl = edge_slices[i]
                np.maximum(worst_edge_delta[sl], delta, out=worst_edge_delta[sl])
            if mx > worst[0]:
                worst = (mx, f, over)
            res.append(dict(action=act.name, frame=f, max_mm=round(mx, 2), over=over))
        print(f"  ACTION {act.name:<18} frames={f0}..{f1} step={step}  "
              f"worst=frame{worst[1]} max={worst[0]:.2f}mm over_gate={worst[2]}")
        # 逐边跨帧最坏增量汇总（真值主判据，docs/123）：不导出全数组（几万边会爆 JSON）
        worst_val = float(worst_edge_delta.max())
        n_over = int((worst_edge_delta > gate).sum())
        n_edges = int(worst_edge_delta.size)
        print(f"    逐边跨帧最坏: max={worst_val:.2f}mm  >gate边={n_over}/{n_edges}")
        edge_summary.append(dict(action=act.name, worst_edge_mm=round(worst_val, 2),
                                 edges_over_gate=n_over, edges_total=n_edges))
    # 复位静音，别把 NLA 状态写脏
    for t in getattr(arm.animation_data, "nla_tracks", []) or []:
        t.mute = False

    rep = dict(generated=datetime.now().isoformat(timespec="seconds"), blend=bpy.data.filepath,
               armature=arm.name, meshes=[p["ob"].name for p in parts],
               height_m=round(height, 4), gate_mm=round(gate, 2),
               poses_run=len(res), frames=res, edge_summary=edge_summary)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, ensure_ascii=False, indent=1)
    print("report →", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
