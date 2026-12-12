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

from riglib import clear_pose, nla_action_map, pick_armature, solo_action  # noqa: E402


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

    # NLA 静音编排收敛进 riglib（147 B2；「存 track 名不存对象」坑见 nla_action_map docstring）
    nla_map = nla_action_map(arm)

    out_d = {}   # bone -> {action: peak_deg}
    for act in acts:
        clear_pose(arm, keep_mode=True)   # 四元数动画不能强设 XYZ，否则 rotation_quaternion 通道失效
        in_nla, slot = solo_action(arm, act, nla_map)
        if not in_nla and act.slots and slot is None and len(act.slots) > 1:
            print(f"  ROT {act.name:<18} 跳过：没有属于骨架 {arm.name} 的 slot")
            continue
        f0, f1 = (int(round(x)) for x in act.frame_range)
        step = max(1, (f1 - f0) // 24)
        peak = {}
        for f in range(f0, f1 + 1, step):
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()   # 5.2 后台 frame_set 不自动刷 depsgraph
            for pb in arm.pose.bones:
                q = pb.rotation_quaternion
                ang = 2 * math.acos(max(-1.0, min(1.0, rest[pb.name].rotation_difference(q).w)))
                deg = math.degrees(ang)
                if deg > peak.get(pb.name, 0):
                    peak[pb.name] = deg
        for b, d in peak.items():
            out_d.setdefault(b, {})[act.name] = round(d, 1)
        print(f"  ROT {act.name:<18} frames={f0}..{f1} 骨数={len(peak)} 峰值max={max(peak.values()):.1f}deg")

    for t in getattr(arm.animation_data, "nla_tracks", []) or []:
        t.mute = False

    with open(out, "w", encoding="utf-8") as f:
        json.dump(out_d, f, ensure_ascii=False, indent=1)
    print("SAVED", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
