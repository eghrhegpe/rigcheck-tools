"""spring_add_thigh_colliders.py — 给 VRM 弹簧加/改大腿 capsule 碰撞体（可复跑的对照实验）

    blender -b --factory-startup -P spring_add_thigh_colliders.py -- <in.blend> <out.blend> [R=0.055] [TAIL=0.26]

为什么需要它：交付件 spring_bone1 里只有 coll_head / coll_chest / coll_waist 三个碰撞体，
大腿上什么都没有——腿抬起来裙子没有可撞对象（SPRING=1 与 SPRING=0 的穿透只差 2%）。
而没有碰撞体时，"裙子弹不起来"看起来像刚度问题，其实是缺件。

坑（踩过）：VRM 加插件的 collider group 引用是按 **uuid** 解析的，且解析发生在**文件加载时**。
同一次会话里 `group.colliders.add()` + 设 name/uuid 不生效（探测结果与原文件逐位相同）；
必须"先建引用并保存 → 重新加载 → 按 uuid 回填 → 再保存"两趟。
"""
from __future__ import annotations

import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.vrm_spring import enable_vrm_addon, spring_bone1, relink_collider_uuids  # noqa: E402


def pass1(path_in, path_out, r, tail):
    bpy.ops.wm.open_mainfile(filepath=path_in)
    enable_vrm_addon()
    sb = spring_bone1()
    src = next(c for c in sb.colliders if c.ui_collider_type.endswith("Capsule"))
    import os as _o
    bones = [b for b in _o.environ.get("BONES", "L_Thigh,R_Thigh").split(",") if b]
    for bone in bones:
        nm = "coll_" + bone
        c = next((x for x in sb.colliders if x.name == nm), None)
        if c is None:
            c = sb.colliders.add()
            c.name = nm
            c.shape_type = src.shape_type
            c.ui_collider_type = src.ui_collider_type
            c.node.bone_name = bone
            cap = c.shape.capsule
            cap.offset = (0.0, -0.02, 0.0)
            cap.tail = (0.0, tail, 0.0)
        c.shape.capsule.radius = r
    g = sb.collider_groups[0]
    have = {x.name for x in g.colliders}
    for bone in bones:
        nm = "coll_" + bone
        if nm not in have:
            g.colliders.add().name = nm
    bpy.ops.wm.save_as_mainfile(filepath=path_out)
    print("PASS1 colliders=%d refs=%d" % (len(sb.colliders), len(sb.collider_groups[0].colliders)))


if __name__ == "__main__":
    a = _argv()
    src, dst = a[0], a[1]
    R = float(a[2]) if len(a) > 2 else 0.055
    TAIL = float(a[3]) if len(a) > 3 else 0.26
    pass1(src, dst, R, TAIL)
    relink_collider_uuids(dst)
    print("DONE %s r=%.3f tail=%.3f" % (dst, R, TAIL))
