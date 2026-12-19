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
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from datetime import datetime

import bpy
import numpy as np

from riglib import (edge_lengths, mesh_children, neutralize_double_deform,  # noqa: E402  （edge_lengths：探针规范实现）
                    pick_armature, rest_arrays, xform)


import os as _rcu_os, sys as _rcu_sys
from rigcheck_util import parse_kv_argv as opts, gate_mm as _gate_mm  # noqa: E402  （R9-F2/F6：CLI 与闸门口径唯一实现）

# 判据版本（R39-F1 / docs/738 方案 A）：改本文件的采样步长、采样姿态集或判词 ⇒ bump。
# 形态同 glb_uv_peek.REV：语义日期串。
ANIM_PROBE_REV = "2026-12-04"   # 2026-12-04 = R38-F15 改绝对增量（压缩侧纳入 over/worst）



# ── --status：只回答「这个文件有没有动画/姿态干扰」，不量形变 ────────────────
# 存在的理由：莲的 GLB 带 3 个 action + 3 条 NLA，Armature 上挂着 agree，
# 42 根骨里 23 根在"静止态"有非零姿态 —— 所有探针量到的其实是动作第 1 帧，
# 而不是资产自己的 T-pose。判据用 matrix_basis（与 rotation_mode 无关），
# 因为 glTF 导入的骨一律 QUATERNION，读 rotation_euler 会永远读到 0。
from mathutils import Matrix as _M  # noqa: E402
from proc_io import write_json  # noqa: E402
from anim_action_eval import (action_evaluation_context, build_action_plan,  # noqa: E402
                              iter_plan_frames, measure_edge_deform)

_ANIM_EPS = 1e-4        # matrix_basis 偏离单位矩阵的相对阈值（≈0.1mm/1m）

def _basis_dev(pb):
    b = pb.matrix_basis
    d = 0.0
    for r in range(4):
        for c in range(4):
            d = max(d, abs(b[r][c] - _M.Identity(4)[r][c]))
    return d

def anim_status(arm):
    ad = arm.animation_data
    acts = [a.name for a in bpy.data.actions]
    nla = [(t.name, [st.action.name for st in t.strips if st.action])
           for t in (ad.nla_tracks if ad else [])]
    cur = ad.action.name if (ad and ad.action) else None
    posed = [(pb.name, _basis_dev(pb)) for pb in arm.pose.bones if _basis_dev(pb) > _ANIM_EPS]
    posed.sort(key=lambda kv: -kv[1])
    state = "ANIMATED" if (acts or nla or cur) else ("POSED" if posed else "CLEAN")
    print(f"ANIM_STATUS {state}  mesh={arm.name}  actions={len(acts)}  "
          f"current={cur}  nla={len(nla)}  posed_bones={len(posed)}/{len(arm.pose.bones)}")
    if acts:
        print(f"  ACTIONS {', '.join(acts[:8])}{' …' if len(acts) > 8 else ''}")
    for name, sname in nla[:6]:
        print(f"  NLA {name} → {', '.join(sname) or '-'}")
    if posed:
        ex = ", ".join(f"{n}({d*1000:.0f}mm)" for n, d in posed[:6])
        print(f"  POSED 偏离 rest 的骨: {ex}")
    print("  ANIM_NOTE 有 actions/NLA/当前动作时，探针写 pose 会被动画覆写 → 先 solo/解绑再量；"
          "POSED 表示静止态本身就不是 bind，读数相对的是这个姿态。")
    print(f"report → status only（未量形变）")
    return 0 if state == "CLEAN" else 2

def main():
    o = opts()
    out = o.get("out", "anim_probe.json")
    step = int(o.get("step", 4))
    pct = float(o.get("height-pct", 0.9))

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    if o.get("status"):
        return anim_status(arm)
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
        rest = edge_lengths(co, ed)
        parts.append(dict(ob=ob, ed=ed, rest=rest))

    height = float(hi[2] - lo[2])
    gate = _gate_mm(height, ratio=pct / 100)
    acts = list(bpy.data.actions)
    print(f"ASSET {arm.name} height={height:.3f}m gate={gate:.1f}mm "
          f"meshes={[p['ob'].name for p in parts]} actions={[a.name for a in acts]}")

    res = []
    edge_summary = []   # 每动作一条：逐边跨帧最坏增量的汇总（真值主判据，docs/123）
    # 动作可能挂在 NLA track（glTF 导出器要求，见芳乃 anim_roundtrip）而非 current action。
    # 绑定计划（含全部 NLA 引用/歧义/slot 校验）唯一实现：anim_action_eval。
    plans = build_action_plan(arm, acts)

    for plan in plans:
        act = plan["action"]
        if plan["ambiguous"]:
            print(f"  AMBIGUOUS {act.name:<18} NLA 引用 {len(plan['refs'])} 条 tracks={plan['tracks']} → 选 {plan['track']}")
        with action_evaluation_context(arm, plan) as ctx:
            bound = ctx.bound
            if bound["skip"]:
                print(f"  ACTION {act.name:<18} 跳过：没有属于骨架 {arm.name} 的 slot")
                continue
            frame_seq = list(iter_plan_frames(plan, step))
            if not frame_seq:
                print(f"  SKIP {act.name:<18} 没有落在采样窗内的帧")
                continue
            f0, f1 = frame_seq[0]["scene_frame"], frame_seq[-1]["scene_frame"]
            worst = (0.0, None, 0)
            # 逐边跨帧最坏增量（真值主判据）：每条边在整段动作里的最坏拉伸/压缩
            worst_edge_delta = np.zeros(sum(len(p["rest"]) for p in parts), dtype=np.float64)
            edge_offset = 0
            edge_slices = []
            for p in parts:
                edge_slices.append(slice(edge_offset, edge_offset + len(p["rest"])))
                edge_offset += len(p["rest"])
            for fr in frame_seq:
                f = fr["scene_frame"]
                ctx.set_frame(f)
                dg = bpy.context.evaluated_depsgraph_get()
                mx, over = 0.0, 0
                for i, p in enumerate(parts):
                    ev = p["ob"].evaluated_get(dg).data
                    pos = np.empty(len(ev.vertices) * 3)
                    ev.vertices.foreach_get("co", pos)
                    pos = xform(p["ob"].matrix_world, pos.reshape(-1, 3))
                    ln = edge_lengths(pos, p["ed"])
                    # 绝对增量与 max/over 由共享度量层给出（口径单源 rigcheck_util.edge_delta_mm）。
                    metric = measure_edge_deform(p["rest"], ln, gate)
                    delta = metric["delta"]
                    mx = max(mx, metric["max_mm"])
                    over += metric["over_count"]
                    sl = edge_slices[i]
                    np.maximum(worst_edge_delta[sl], delta, out=worst_edge_delta[sl])
                if mx > worst[0]:
                    worst = (mx, f, over)
                rec = dict(action=act.name, frame=f, max_mm=round(mx, 2), over=over)
                if fr["action_frame"] != f:
                    rec["action_frame"] = fr["action_frame"]
                    rec["sampling_domain"] = fr["domain"]
                res.append(rec)
            print(f"  ACTION {act.name:<18} frames={f0}..{f1} step={step}  "
                  f"worst=frame{worst[1]} max={worst[0]:.2f}mm over_gate={worst[2]}")
            # 逐边跨帧最坏增量汇总（真值主判据，docs/123）：不导出全数组（几万边会爆 JSON）
            worst_val = float(worst_edge_delta.max())
            n_over = int((worst_edge_delta > gate).sum())
            n_edges = int(worst_edge_delta.size)
            print(f"    逐边跨帧最坏: max={worst_val:.2f}mm  >gate边={n_over}/{n_edges}")
            edge_summary.append(dict(action=act.name, worst_edge_mm=round(worst_val, 2),
                                     edges_over_gate=n_over, edges_total=n_edges))

    rep = dict(generated=datetime.now().isoformat(timespec="seconds"), blend=bpy.data.filepath,
               armature=arm.name, meshes=[p["ob"].name for p in parts],
               height_m=round(height, 4), gate_mm=round(gate, 2),
               # 判据版本（R39-F1）：改本文件的采样/判词 ⇒ bump。冻结副本的键
               # 是 asset.json 的 checks.anim_probe.tool_rev。
               tool_rev=ANIM_PROBE_REV,
               poses_run=len(res), frames=res, edge_summary=edge_summary)
    write_json(out, rep, indent=1)
    print("report →", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
