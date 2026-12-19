"""anim_fix_modes.py — 把骨架的 rotation_mode 归一为 QUATERNION，保姿态

    blender -b --factory-startup --python _rigcheck/fix_anim_modes.py -- <in.blend> <out.blend>

为什么需要它（`133`）：交付 blend 里有骨停在 euler 模式（ZXY/YXZ/YZX），而动作键的是
`rotation_quaternion`。键被静默忽略 → 导出器认为「这段动画没有任何变化」→ 整段压成
首末两帧。形状完全合法（有 animation / sampler / 时长），引擎里播起来是定格。

**触发面比想象的小、后果比想象的大**：芳乃 `afraid_retarget` 的 22 根键骨里只有
`DEF-shoulder.L/R` 两根是 YXZ，其余 20 根正常——只是这两根不匹配，整段 219 个通道
全成常量。所以「有几根是欧拉」不能当严重度看，一根就够。

罪魁是 `riglib.clear_pose()` 默认 `pb.rotation_mode = "XYZ"`，它又把结果存回 blend；
随后的脚本照着 `rotation_quaternion` 打键，就全死在欧拉骨上。

两道安全网：
1. **有 euler 键就拒绝**。若某动作真有 `rotation_euler` 的 fcurve，切模式会让它当场失效。
   宁可报错退出，也不能把一条活的动作改成死的。
2. **切完逐骨校验 `matrix_basis`**。euler 值先转成四元数再切模式，理论上姿态不变；
   但理论不算数，切完拿矩阵逐骨比一遍，任一根偏差 > 1e-5 就报错。

`clear_pose` 那个默认值本身也该改，但它在四个脚本里被当「手写 euler 合成姿态」的入口用，
改动面比这里大。本次只修数据，不改调用约定。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from core.cli import payload as _argv  # noqa: E402

import sys

import bpy
from mathutils import Matrix

def main():
    a = _argv()
    if len(a) < 2:
        print("用法: -- <in.blend> <out.blend> [--arm NAME]", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    SRC, OUT = a[0], a[1]
    rest = a[2:]
    ARM = rest[rest.index("--arm") + 1] if "--arm" in rest else None

    bpy.ops.wm.open_mainfile(filepath=SRC)

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    arm = bpy.data.objects.get(ARM) if ARM else max(
        arms, key=lambda o: sum(1 for b in o.data.bones if b.name.startswith("DEF-")))
    print(f"ARM|{arm.name} bones={len(arm.data.bones)}")


    def all_fcurves(act):
        """5.x 的 Action 已无 .fcurves（改成 layers/strips/channelbags 槽位）。"""
        fcs = list(act.fcurves) if hasattr(act, "fcurves") else []
        if not fcs:
            for lay in getattr(act, "layers", []):
                for st in lay.strips:
                    for cb in getattr(st, "channelbags", []):
                        fcs.extend(cb.fcurves)
        return fcs


    # —— 安全网 1：任何 euler 键都拒绝 ——
    bad = []
    for act in bpy.data.actions:
        for fc in all_fcurves(act):
            if fc.data_path.endswith("rotation_euler"):
                bad.append(f"{act.name}:{fc.data_path}")
    if bad:
        print(f"REFUSE|{len(bad)} 条 rotation_euler fcurve，切模式会让它们失效：{bad[:4]}")
        raise SystemExit(1)
    print("CHECK_EULER|none")

    # —— 转模式：euler 值先转四元数，再切 ——
    before = {pb.name: pb.matrix_basis.copy() for pb in arm.pose.bones}
    mode_cnt = {}
    converted = []
    for pb in arm.pose.bones:
        mode_cnt[pb.rotation_mode] = mode_cnt.get(pb.rotation_mode, 0) + 1
        if pb.rotation_mode == "QUATERNION":
            continue
        q = pb.rotation_euler.to_quaternion()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = q
        converted.append(pb.name)
    print(f"MODE_BEFORE|{mode_cnt}")
    print(f"CONVERTED|{len(converted)}")
    if converted:
        print(f"  {converted[:8]}{' ...' if len(converted) > 8 else ''}")

    # —— 安全网 2：逐骨校验姿态矩阵 ——
    worst, worst_bone = 0.0, None
    for pb in arm.pose.bones:
        b = before[pb.name]
        c = pb.matrix_basis
        d = max(abs(b[i][j] - c[i][j]) for i in range(4) for j in range(4))
        if d > worst:
            worst, worst_bone = d, pb.name
    print(f"POSE_DELTA|max={worst:.2e} bone={worst_bone}")
    if worst > 1e-5:
        print(f"REFUSE|姿态漂移 {worst:.2e} 超线，不写文件")
        raise SystemExit(1)

    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print(f"DONE|{OUT}")


if __name__ == "__main__":
    main()
