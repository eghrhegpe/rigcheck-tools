"""ikfk_wire.py — 修 Rigify 式骨架「控制层空转」：成对 FK/IK 拷贝去重（FK=1、IK=0），并当场验证

    blender -b rig.blend -P ikfk_wire.py -- --out rig_ikfk.blend [--bone foot.L]

病在哪（2026-12-05 实测 `bind_koharu_obj8k_split.blend`）：ORG-thigh.L 上挂着两条
COPY_TRANSFORMS——一条指向 `thigh_fk.L`、一条指向 `thigh_ik.L`，**influence 都是 1.0**，
没有 IK_FK 驱动。结果永远是后一条（IK）赢：
  · 转 FK 控制骨 → 顶点位移 0.05mm（看着摆了，网格没动）
  · 切 IK_FK=1 再求值一次 → 53.91mm（所以「切了没反应」是驱动没求值，不是骨坏了）
这种「控制层空转」会被全身缩略图掩盖，也被 `probe_deform` 记成 `blocked_by_constraints` 跳过。

本脚本只做一件事：把成对 COPY_TRANSFORMS 去重成确定值——FK 拷贝 influence=1.0、
IK 拷贝=0.0（先让 FK 控制骨真正接上形变骨；IK 通道靠 rig 自身的 MCH 链仍然可用），
然后两种模式各量一次位移。没做成 IK_FK 驱动版：实测挂 driver 后两种模式都是 0.00mm
（driver 在 headless 下没求值），确定性赋值才可复现。
**写新文件，不覆盖原件**（`--out` 必填）。

判词：IKFK_OK 两种控制都 >1mm；FK_MODE_DEAD / IK_MODE_DEAD / BOTH_DEAD / NO_PAIR 定位坏在哪。
"""
from __future__ import annotations

import math
import os
import sys

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv as opts  # noqa: E402
from riglib import clear_pose, mesh_children, pick_armature, sample_world  # noqa: E402


def side_of(name):
    for s in (".L.", ".R.", "_L.", "_R."):
        if s in name:
            return "L" if s.startswith((".L", "_L")) else "R"
    for s in (".L", ".R", "_L", "_R"):
        if name.endswith(s):
            return s[-1].upper()
    return None


def ikfk_source(arm, side):
    for pb in arm.pose.bones:
        if "IK_FK" in pb.keys() and (side is None or side_of(pb.name) == side):
            return pb
    return None


def pair_of(pb):
    """把同一根骨上的 COPY_TRANSFORMS 分成 fk / ik 两拨"""
    fk, ik = [], []
    for c in pb.constraints:
        if c.type != "COPY_TRANSFORMS":
            continue
        t = (getattr(c, "subtarget", "") or "").lower()
        if "_fk" in t or t.endswith("fk"):
            fk.append(c)
        elif "_ik" in t or "ik_target" in t or "_ik." in t:
            ik.append(c)
    return fk, ik


def wire(arm, side):
    """给成对约束挂 IK_FK 驱动，返回改动条数"""
    src = ikfk_source(arm, side)
    if src is None:
        return 0, None
    n = 0
    for pb in arm.pose.bones:
        fk, ik = pair_of(pb)
        if not fk or not ik:
            continue
        # 先做确定性一版：FK 拷贝 1.0、IK 拷贝 0.0，让控制骨真的接上形变骨
        for c in fk:
            c.influence = 1.0
            c.mute = False
            n += 1
        for c in ik:
            c.influence = 0.0
            n += 1
    return n, src


def wire_one(arm, cons, src, expr, _n):
    d = cons.driver_add("influence")
    for d in (d if isinstance(d, (list, tuple)) else [d]):
        drive = getattr(d, "driver", None)
        if drive is None:
            continue
        for v in list(drive.variables):
            drive.variables.remove(v)
        var = drive.variables.new()
        var.name = "IK_FK"
        var.type = "SINGLE_PROP"
        var.targets[0].id = arm
        var.targets[0].data_path = f'pose.bones["{src.name}"]["IK_FK"]'
        drive.type = "SCRIPTED"
        drive.expression = expr


def disp_of(arm, meshes, fn):
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    p0 = sample_world(meshes, bpy.context.evaluated_depsgraph_get(), want_edges=False)
    fn()
    bpy.context.view_layer.update()
    bpy.context.view_layer.update()
    p1 = sample_world(meshes, bpy.context.evaluated_depsgraph_get(), want_edges=False)
    return max(float(np.linalg.norm(p1[k] - p0[k], axis=1).max()) for k in p0) * 1000.0


def main():
    o = opts()
    out = o.get("out")
    if not out:
        print("USAGE --out new.blend [--bone foot.L]")
        return 2
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)
    probe = o.get("bone", "foot.L")
    side = side_of(probe) or "L"

    n, src = wire(arm, side)
    if src is None:
        print(f"NO_PAIR 没有带 IK_FK 属性的骨（side={side}），这不是 Rigify 式双拷贝骨架")
        return 3
    print(f"WIRE {n} 条约束归一（FK=1.0 / IK=0.0，源 {src.name}）")

    stem = probe.split(".")[0]
    fk_name = f"{stem}_fk.{side}"
    ik_name = f"{stem}_ik.{side}"

    def fk_mode():
        src["IK_FK"] = 1.0
        pb = arm.pose.bones.get(fk_name)
        if pb:
            pb.rotation_mode = "XYZ"
            pb.rotation_euler[0] = math.radians(35)

    def ik_mode():
        src["IK_FK"] = 0.0
        pb = arm.pose.bones.get(ik_name)
        if pb:
            pb.location[2] = 0.05

    d_fk = disp_of(arm, meshes, fk_mode) if fk_name in arm.pose.bones else -1
    d_ik = disp_of(arm, meshes, ik_mode) if ik_name in arm.pose.bones else -1
    print(f"VERIFY {fk_name} 35° @IK_FK=1 → {d_fk:.2f}mm")
    print(f"VERIFY {ik_name} +50mmZ @IK_FK=0 → {d_ik:.2f}mm")

    clear_pose(arm, keep_mode=True)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(out))
    print(f"SAVE {out}")

    if d_fk < 1.0 and d_ik < 1.0:
        verdict = "BOTH_DEAD"
    elif d_fk < 1.0:
        verdict = "FK_MODE_DEAD"
    elif d_ik < 1.0:
        verdict = "IK_MODE_DEAD"
    else:
        verdict = "IKFK_OK"
    print("判词:", verdict)
    return 0 if verdict == "IKFK_OK" else 1


if __name__ == "__main__":
    sys.exit(main())
