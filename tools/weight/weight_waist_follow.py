"""weight_waist_follow.py — 把裙"腰口下沿"那一圈顶点按 W 分给更近侧的大腿骨（默认 z 0.49–0.54、W=0.6）。

    blender -b <in.blend> --factory-startup -P tools/weight/weight_waist_follow.py -- <out.blend> [ZLO=0.49] [ZHI=0.54] [W=0.6]

为什么：60°/90° 的残余穿透全部落在 z 0.521–0.526 这一圈（紧贴腰口 0.545）。
这一圈权重几乎全在骨盆/SKIRT-ROOT 上，而 VRM 的碰撞体只推**骨**，
推不动"绑在骨盆上的布"。给这圈加一点大腿权重，T-pose 下位置不变（LBS 静止即恒等），
只在抬腿时跟着腿走——这是唯一不靠布料求解就能救绑定层的办法。
"""
from __future__ import annotations

import sys

import os

import bpy
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.weight import ensure_group  # noqa: E402


def main(a):
    out = a[0]
    zlo = float(a[1]) if len(a) > 1 else 0.49
    zhi = float(a[2]) if len(a) > 2 else 0.54
    W = float(a[3]) if len(a) > 3 else 0.6

    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    bones = {}
    for nm in ("L_Thigh", "R_Thigh"):
        b = arm.data.bones.get(nm)
        if b:
            bones[nm] = (arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)

    def dist_to_axis(p, h, t):
        ax = t - h
        L = ax.length
        u = ax / L
        rel = p - h
        s = max(0.0, min(L, rel.dot(u)))
        return (rel - u * s).length

    touched = {}
    for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
        names = {g.name for g in ob.vertex_groups}
        if not any(n.startswith("SKIRT-") for n in names):
            continue
        upload = {}
        mw = ob.matrix_world
        for v in ob.data.vertices:
            p = mw @ v.co
            if not (zlo <= p.z <= zhi):
                continue
            best, bd = None, 1e9
            for nm, (h, t) in bones.items():
                d = dist_to_axis(p, h, t)
                if d < bd:
                    best, bd = nm, d
            if best is None or bd > 0.30:
                continue
            upload.setdefault(best, []).append((v.index, bd))
            touched[ob.name] = touched.get(ob.name, 0) + 1
        norm = os.environ.get("NORM", "1") == "1"
        for nm, items in upload.items():
            g = ensure_group(ob, nm)
            # 依到腿轴距离做一处渐变：越靠近腿权重越高，避免腰口出现硬折线
            for idx, bd in items:
                k = max(0.0, min(1.0, 1.0 - bd / 0.30))
                share = os.environ.get("SHARE")
                if share:
                    sv = float(share)
                    tv = ob.data.vertices[idx]
                    tot = sum(gg.weight for gg in tv.groups)
                    if tot > 1e-6:
                        for gg in list(tv.groups):
                            ob.vertex_groups[gg.group].add([idx], gg.weight / tot * (1.0 - sv), "REPLACE")
                    g.add([idx], sv, "REPLACE")
                    continue
                g.add([idx], W * (0.5 + 0.5 * k), "REPLACE")
                if norm:
                    # 源资产这一圈权重和本来就 >1（Blender 形变时会归一），
                    # 不归一的话 W 会被稀释：0.6 实际只有 0.27。这里显式归一。
                    tot = 0.0
                    for gg in ob.data.vertices[idx].groups:
                        tot += gg.weight
                    if tot > 1e-6:
                        for gg in list(ob.data.vertices[idx].groups):
                            vg = ob.vertex_groups[gg.group]
                            vg.add([idx], gg.weight / tot, "REPLACE")

    print("WAIST_TOUCH %s z=[%.3f,%.3f] W=%.2f" % (touched, zlo, zhi, W))
    bpy.ops.wm.save_as_mainfile(filepath=out)
    print("DONE %s" % out)


if __name__ == "__main__":
    main(_argv())
