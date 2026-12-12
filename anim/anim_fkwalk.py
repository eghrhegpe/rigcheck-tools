"""FK 走 cycle：给"非 Rigify"骨架（mixamo 类）用的最小走循环生成器。

动因（2026-12-09）：`anim_walkgen.py` 写死 Rigify 命名（`DEF-foot.L` / `thigh_fk.*`），
mixamo 类骨架直接 KeyError 退出。本脚本只做三件事：
1. 按骨名族自动找腿/髋/臂（mixamorig:* 与 DEF-* 两族都认）；
2. 逐骨**实测摆动轴**（腿的前后方向在 mixamo 上是 Z，不是 X；Rigify 是 X）；
3. 生成 24 帧走循环 + 落地读数（脚底 z 区间、支撑相滑移）。

不解决的问题：没有 IK，支撑相必然有轻穿/浮空与滑移；数值只报不改。
"""
import argparse
import json
import math
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import os
import sys
from rig.rig_names import resolver
import numpy as np
from mathutils import Euler, Vector

# 骨名族：语义 → 候选（顺序即优先）
FAMILIES = {
    "upleg": ["DEF-thigh", "thigh_fk", "mixamorig:{S}UpLeg", "{S}UpLeg"],
    "leg": ["DEF-shin", "shin_fk", "mixamorig:{S}Leg", "{S}Leg"],
    "foot": ["DEF-foot", "mixamorig:{S}Foot", "{S}Foot"],
    "toe": ["DEF-toe", "mixamorig:{S}ToeBase", "{S}ToeBase"],
    "arm": ["DEF-upper_arm", "mixamorig:{S}Arm", "{S}Arm"],
    "forearm": ["DEF-forearm", "mixamorig:{S}ForeArm", "{S}ForeArm"],
    "hand": ["DEF-hand", "mixamorig:{S}Hand", "{S}Hand"],
}
SIDES = {"L": "Left", "R": "Right"}


def find_bone(arm, key, side):
    for pat in FAMILIES[key]:
        for s, long_side in (("L", "Left"), ("R", "Right")):
            if s != side:
                continue
            name = pat.replace("{S}", long_side).replace(".L", ".L").replace(".R", ".R")
            if pat.endswith(".L") or pat.endswith(".R"):
                name = pat[:-2] + "." + side
            if name in arm.data.bones:
                return arm.data.bones[name].name
    return None


def bone_of(arm, key, side):
    """委托 rig_names（2026-12-09）：Rigify `DEF-thigh`/`DEF-thigh.L` 与 mixamo 两族都认。"""
    return resolver(arm)({"upleg": "thigh", "leg": "shin", "foot": "foot", "toe": "toe",
                          "arm": "upper", "forearm": "fore", "hand": "hand"}[key], side)


def _legacy_bone_of(arm, key, side):
    for pat in FAMILIES[key]:
        if "{S}" in pat:
            n = pat.replace("{S}", SIDES[side])
        else:
            n = pat if pat.endswith(tuple(".LR")) else pat
            if pat.endswith(".L"):
                n = pat[:-2] + "." + side
            elif pat.endswith(".R"):
                n = pat[:-2] + "." + side
            else:
                n = pat
        if n in arm.data.bones:
            return n
    return None


def probe_axis(arm, bone, watch, target="x", deg=20.0):
    """转该骨一圈轴向，看 watch 骨 head 的位移，返回主轴字母与位移量。"""
    best = (None, -1.0)
    if bone not in arm.pose.bones:
        return None, 0.0
    for axis in "XYZ":
        for q in arm.pose.bones:
            q.rotation_mode = "XYZ"
            q.rotation_euler = Euler((0, 0, 0), "XYZ")
        bpy.context.view_layer.update()
        p0 = arm.matrix_world @ arm.pose.bones[watch].head

        pb = arm.pose.bones[bone]
        v = [0.0, 0.0, 0.0]
        v["XYZ".index(axis)] = math.radians(deg)
        pb.rotation_euler = Euler(tuple(v), "XYZ")
        bkey = "x" if target == "x" else "z"
        bpy.context.view_layer.update()
        p1 = arm.matrix_world @ arm.pose.bones[watch].head
        d = abs((p1 - p0).x) if target == "x" else abs((p1 - p0).z)
        if d > best[1]:
            best = (axis, d)
    for q in arm.pose.bones:
        q.rotation_euler = Euler((0, 0, 0), "XYZ")
    bpy.context.view_layer.update()
    return best


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", default=None, help="可省：run.py 已先打开 blend")
    ap.add_argument("--write", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--frames", type=int, default=24)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--leg", type=float, default=24.0, help="髋前后摆幅（度）")
    ap.add_argument("--knee", type=float, default=38.0)
    ap.add_argument("--arm", type=float, default=16.0, help="臂前后摆幅（度）")
    a = ap.parse_args(argv)

    if a.blend:
        bpy.ops.wm.open_mainfile(filepath=a.blend)
    sc = bpy.context.scene
    sc.render.fps = a.fps
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if arm.data.pose_position != "POSE":
        arm.data.pose_position = "POSE"
    for q in arm.pose.bones:
        q.rotation_mode = "XYZ"
        q.rotation_euler = Euler((0, 0, 0), "XYZ")
        q.location = (0, 0, 0)
        q.scale = (1, 1, 1)
    bpy.context.view_layer.update()

    B = {}
    for side in ("L", "R"):
        for key in FAMILIES:
            B[(side, key)] = bone_of(arm, key, side)
    hips = next((n for n in ("hips", "mixamorig:Hips", "DEF-hips", "Hips") if n in arm.data.bones), None)
    if not hips:
        hips = next((b.name for b in arm.data.bones if b.name.lower().endswith("hips")), None)
    missing = [f"{k[0]}:{k[1]}" for k, v in B.items() if not v]
    if missing or not hips:
        print(json.dumps({"status": "SKIP", "reason": "骨名族未覆盖", "missing": missing, "hips": hips},
                         ensure_ascii=False))
        return 0

    # 轴实测
    axK = {}
    for side in ("L", "R"):
        ax, d = probe_axis(arm, B[(side, "upleg")], B[(side, "foot")], "x")
        axK[("leg", side)] = ax
        ax2, d2 = probe_axis(arm, B[(side, "leg")], B[(side, "foot")], "x")
        axK[("knee", side)] = ax2
        ax3, d3 = probe_axis(arm, B[(side, "arm")], B[(side, "hand")], "x")
        axK[("arm", side)] = ax3
    # 膝屈曲方向：+10° 后踝（foot head）应向 -x 走，否则取反（左右镜像骨 roll 不同）
    kneeSign = {}
    for side in ("L", "R"):
        for q in arm.pose.bones:
            q.rotation_euler = Euler((0, 0, 0), "XYZ")
        bpy.context.view_layer.update()
        p0 = arm.matrix_world @ arm.pose.bones[B[(side, "foot")]].head
        pb = arm.pose.bones[B[(side, "leg")]]
        v = [0.0, 0.0, 0.0]
        v["XYZ".index(axK[("knee", side)])] = math.radians(10)
        pb.rotation_euler = Euler(tuple(v), "XYZ")
        bpy.context.view_layer.update()
        p1 = arm.matrix_world @ arm.pose.bones[B[(side, "foot")]].head
        kneeSign[side] = 1.0 if (p1 - p0).x < 0 else -1.0
        for q in arm.pose.bones:
            q.rotation_euler = Euler((0, 0, 0), "XYZ")
    bpy.context.view_layer.update()

    # 髋抬轴：让 hips head 的 z 变化最大的本地平移轴
    best_lift = ("Y", -1.0)
    for axis in "XYZ":
        arm.pose.bones[hips].location = (0, 0, 0)
        bpy.context.view_layer.update()
        p0 = arm.matrix_world @ arm.pose.bones[hips].head
        v = [0, 0, 0]
        v["XYZ".index(axis)] = 0.01
        arm.pose.bones[hips].location = Vector(v)
        bpy.context.view_layer.update()
        p1 = arm.matrix_world @ arm.pose.bones[hips].head
        dz = abs((p1 - p0).z)
        if dz / 0.01 > best_lift[1]:
            best_lift = (axis, dz / 0.01)
    arm.pose.bones[hips].location = (0, 0, 0)
    bpy.context.view_layer.update()

    def key_rot(pb, frame, axis, deg):
        e = [0.0, 0.0, 0.0]
        e["XYZ".index(axis)] = math.radians(deg)
        pb.rotation_euler = Euler(tuple(e), "XYZ")
        pb.keyframe_insert("rotation_euler", frame=frame)

    def foot_min():
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        zs = []
        for ob in meshes:
            ev = ob.evaluated_get(dg)
            me = ev.to_mesh()
            mw = ev.matrix_world
            vs = [v.co for v in me.vertices]
            step = max(1, len(vs) // 4000)
            for i in range(0, len(vs), step):
                z = (mw @ vs[i]).z
                if z < 0.12:
                    zs.append(z)
            ev.to_mesh_clear()
        return min(zs) if zs else 9.99

    N = a.frames
    P = 2 * math.pi
    for f in range(N):
        p = P * f / N
        for q in arm.pose.bones:
            q.rotation_euler = Euler((0, 0, 0), "XYZ")
        leg_swing = a.leg * math.sin(p)
        key_rot(arm.pose.bones[B[("L", "upleg")]], f + 1, axK[("leg", "L")], leg_swing)
        key_rot(arm.pose.bones[B[("R", "upleg")]], f + 1, axK[("leg", "R")], -leg_swing)
        kL = a.knee * max(0.0, math.sin(p + math.pi * 0.75))
        kR = a.knee * max(0.0, math.sin(p - math.pi * 0.25))
        key_rot(arm.pose.bones[B[("L", "leg")]], f + 1, axK[("knee", "L")], kneeSign["L"] * kL)
        key_rot(arm.pose.bones[B[("R", "leg")]], f + 1, axK[("knee", "R")], kneeSign["R"] * kR)
        key_rot(arm.pose.bones[B[("L", "foot")]], f + 1, axK[("knee", "L")], -(leg_swing + kL) * 0.5)
        key_rot(arm.pose.bones[B[("R", "foot")]], f + 1, axK[("knee", "R")], (leg_swing + kR) * 0.5)
        # 臂反向摆
        key_rot(arm.pose.bones[B[("L", "arm")]], f + 1, axK[("arm", "L")], -a.arm * math.sin(p))
        key_rot(arm.pose.bones[B[("R", "arm")]], f + 1, axK[("arm", "R")], a.arm * math.sin(p))
        lift = 0.026 - 0.008 * (1 - math.cos(2 * p)) / 2
        v = [0.0, 0.0, 0.0]
        v["XYZ".index(best_lift[0])] = lift
        pb = arm.pose.bones[hips]
        pb.location = Vector(v)
        pb.keyframe_insert("location", frame=f + 1)

    sc.frame_start, sc.frame_end = 1, N
    frames = []
    for f in range(1, N + 1):
        sc.frame_set(f)
        z = foot_min()
        tl = arm.matrix_world @ arm.pose.bones[B[("L", "toe")]].head
        tr = arm.matrix_world @ arm.pose.bones[B[("R", "toe")]].head
        frames.append({"f": f, "z": round(z, 4), "toeLx": round(tl.x, 3), "toeRx": round(tr.x, 3)})
    zmin = min(f["z"] for f in frames)
    zmax = max(f["z"] for f in frames)
    # 支撑相滑移：脚底贴近地面（z < 8 mm）的帧里 toe x 的极差
    def slip(key):
        xs = [f[key] for f in frames if f["z"] < 0.008]
        return round((max(xs) - min(xs)) * 1000, 1) if len(xs) > 1 else None

    out = {
        "status": "OK",
        "bone_map": {f"{k[0]}:{k[1]}": v for k, v in B.items()} | {"hips": hips},
        "axis": {f"{k[0]}:{k[1]}": v for k, v in axK.items()} | {"hips_lift": best_lift[0], "hips_lift_gain": round(best_lift[1], 3), "knee_sign": kneeSign},
        "frames": N,
        "fps": a.fps,
        "foot_z_mm": [round(zmin * 1000, 1), round(zmax * 1000, 1)],
        "slip_mm": {"L": slip("toeLx"), "R": slip("toeRx")},
        "per_frame": frames,
    }
    if a.write:
        bpy.ops.wm.save_as_mainfile(filepath=a.write)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
    print("FKWALK " + json.dumps({k: out[k] for k in ("status", "axis", "foot_z_mm", "slip_mm")}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]))
