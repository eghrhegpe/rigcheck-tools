"""anim_rot_probe.py — 量动作里每个骨的实际峰值旋转角（相对 rest）

用法：
  blender -b <blend> --python _rigcheck/anim_rot_probe.py -- <blend> <out.json>

逐动作逐骨量四元数与 rest 的夹角，取峰值。输出 {bone: {action: peak_deg}}，
供 attribute_deform.py 把 rest ±45° 形变按幅度折算成动作里的估计形变。

147 A2 口径对齐（此前三处偏差全修）：
- 骨架用 riglib.pick_armature（旧版按「名字不含 Metarig」过滤，自挑无判据）
- 挂动作用 riglib.bind_action（旧版裸赋值 animation_data.action 不绑 slot——
  Blender 4.4+ 分 slot，裸挂 =「换了动作、画面没换」，四元数读数拿错/拿空）
- 静音编排对齐 anim_probe 规范（存 track 名不存对象：bpy 集合 wrapper 身份比较恒 False）；
  非 NLA 动作也静音全部 track（否则交付动作持续驱动污染读数，docs/115 芦花 337mm 假数）
"""
import json
import math
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

from riglib import pick_armature  # noqa: E402
from proc_io import write_json  # noqa: E402
from anim_action_eval import (action_evaluation_context, action_window,  # noqa: E402
                              build_action_plan, iter_plan_frames)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    blend, out = argv[0], argv[1]
    bpy.ops.wm.open_mainfile(filepath=blend)

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2

    rest = {b.name: b.rotation_quaternion.copy() for b in arm.pose.bones}
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"

    acts = list(bpy.data.actions)
    print("ACTIONS:", [a.name for a in acts])

    plans = build_action_plan(arm, acts)
    out_d = {}   # bone -> {action: peak_deg}
    for plan in plans:
        act = plan["action"]
        if plan["ambiguous"]:
            print(f"  ROT {act.name:<18} NLA 多重引用 {len(plan['refs'])} 条 → 选 {plan['track']}")
        with action_evaluation_context(arm, plan) as ctx:
            bound = ctx.bound
            if bound["skip"]:
                print(f"  ROT {act.name:<18} 跳过：没有属于骨架 {arm.name} 的 slot")
                continue
            _, f0, f1 = action_window(act, 1)
            step = max(1, (f1 - f0) // 24)
            frame_seq = list(iter_plan_frames(plan, step))
            f0 = frame_seq[0]["scene_frame"] if frame_seq else f0
            f1 = frame_seq[-1]["scene_frame"] if frame_seq else f1
            peak = {}
            for _fr in frame_seq:
                ctx.set_frame(_fr["scene_frame"])
                for pb in arm.pose.bones:
                    q = pb.rotation_quaternion
                    ang = 2 * math.acos(max(-1.0, min(1.0, rest[pb.name].rotation_difference(q).w)))
                    deg = math.degrees(ang)
                    if deg > peak.get(pb.name, 0):
                        peak[pb.name] = deg
            for b, d in peak.items():
                out_d.setdefault(b, {})[act.name] = round(d, 1)
            print(f"  ROT {act.name:<18} frames={f0}..{f1} 骨数={len(peak)} 峰值max={max(peak.values()):.1f}deg")

    write_json(out, out_d, indent=1)
    print("SAVED", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
