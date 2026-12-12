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

import sys

import addon_utils
import bpy


def _addon():
    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)


def _sb():
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    return arm.data.vrm_addon_extension.spring_bone1


def pass1(path_in, path_out, r, tail):
    bpy.ops.wm.open_mainfile(filepath=path_in)
    _addon()
    sb = _sb()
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


def pass2(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    _addon()
    sb = _sb()
    cols = {c.name: c for c in sb.colliders}
    g = sb.collider_groups[0]
    fixed = 0
    for it in g.colliders:
        c = cols.get(it.name)
        if c is not None and it.collider_uuid != c.uuid:
            it.collider_uuid = c.uuid
            fixed += 1
    bpy.ops.wm.save_as_mainfile(filepath=path)
    print("PASS2 fixed=%d refs=%s" % (fixed, [i.name for i in g.colliders]))


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:]
    src, dst = a[0], a[1]
    R = float(a[2]) if len(a) > 2 else 0.055
    TAIL = float(a[3]) if len(a) > 3 else 0.26
    pass1(src, dst, R, TAIL)
    pass2(dst)
    print("DONE %s r=%.3f tail=%.3f" % (dst, R, TAIL))
