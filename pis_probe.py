# -*- coding: utf-8 -*-
"""pis_probe.py — 姿态插值平滑度（PIS）探针：中点姿态形变 vs 两端形变的线性平均。

    blender -b <bind.blend> --python _rigcheck/pis_probe.py -- --pairs 5 --deg 25 --out pis.json

为什么：消融回答「哪根骨在拉」，但不回答「权重场整体有多不平滑」。PIS 不需要训练、不需要标注，
对随机两组姿态各摆一次、取中点再摆一次，比较 `p_mid` 与 `(p_A+p_B)/2` 的差，指出最不稳定的顶点区。
中点口径：各 pose bone 的 matrix_basis 取线性平均（Blender 自动分解成 loc/rot/scale），
也就是「变换层面插值」，这与 PIS 的思路一致。
"""
import json
import os
import random
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pose import pose_util    # noqa: E402
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）

MASK_D = 0.06   # 关节屏蔽半径：离任意 DEF 骨头 6cm 内视为「正常关节带」
CTRLS = ["spine_fk.002", "chest", "neck", "upper_arm_fk.L", "upper_arm_fk.R",
         "forearm_fk.L", "forearm_fk.R", "thigh_fk.L", "thigh_fk.R", "spine_fk.001"]


def _opt(flag, default=None):
    a = sys.argv
    return a[a.index(flag) + 1] if flag in a else default


def arm_of():
    return next(o for o in bpy.data.objects if o.type == "ARMATURE" and "DEF-spine.001" in o.pose.bones)


def clear(arm):
    for pb in arm.pose.bones:
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.rotation_euler = (0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)


def snapshot(meshes):
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    out = []
    for ob in meshes:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        out.append([ob.matrix_world @ v.co.copy() for v in me.vertices])
        ev.to_mesh_clear()
    return out


def main():
    pairs = int(_opt("--pairs", "5"))
    deg = float(_opt("--deg", "25"))
    out = _opt("--out", "pis.json")
    random.seed(7)
    arm = arm_of()
    pose_util.unmute_all()
    if arm.animation_data:
        arm.animation_data.action = None
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.vertex_groups]
    mask_flag = "--mask-joints" in sys.argv
    heads = [(arm.matrix_world @ pb.head) for pb in arm.pose.bones if pb.name.startswith("DEF-")]
    masks = {}
    if mask_flag:
        for ob in meshes:
            mw = ob.matrix_world
            masks[ob.name] = [min(((mw @ v.co) - hh).length for hh in heads) < MASK_D for v in ob.data.vertices]
    bones = [b for b in CTRLS if b in arm.pose.bones]
    rows = []
    for pi in range(pairs):
        cfg = {b: (random.uniform(-deg, deg), random.choice("XYZ")) for b in bones}
        cfg2 = {b: (random.uniform(-deg, deg), random.choice("XYZ")) for b in bones}
        basis = {}
        for tag, c in (("A", cfg), ("B", cfg2)):
            clear(arm)
            for b, (d, ax) in c.items():
                pose_util.set_world(arm.pose.bones[b], ax, d)
            basis[tag] = {pb.name: pb.matrix_basis.copy() for pb in arm.pose.bones}
            snap = snapshot(meshes)
            if tag == "A":
                snaps = {"A": snap}
            else:
                snaps["B"] = snap
        clear(arm)
        for pb in arm.pose.bones:
            ma, mb = basis["A"][pb.name], basis["B"][pb.name]
            pb.matrix_basis = (ma + mb) * 0.5
        snaps["M"] = snapshot(meshes)
        clear(arm)
        worst = []
        for i, ob in enumerate(meshes):
            pa, pb_, pm = snaps["A"][i], snaps["B"][i], snaps["M"][i]
            d2, idx = 0.0, 0
            m = masks.get(ob.name) if mask_flag else None
            for j in range(len(pa)):
                if m is not None and m[j]:
                    continue
                e = (pm[j] - (pa[j] + pb_[j]) * 0.5).length * 1000.0
                if e > d2:
                    d2, idx = e, j
            worst.append((round(d2, 2), ob.name, idx))
        worst.sort(reverse=True)
        rows.append({"pair_idx": pi, "worst": worst[:5]})
        print(f"PAIR {pi}{' [关节已屏蔽]' if mask_flag else ''}: " + " | ".join(f"{w[0]:.1f}mm @{w[1][-6:]}" for w in worst[:3]))
    write_json(out, {'pairs': pairs, 'deg': deg, 'rows': rows}, indent=1)
    print("→", out)


if __name__ == "__main__":
    main()
