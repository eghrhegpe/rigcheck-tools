"""在指定骨上补一个球碰撞体（默认髋褶：L_Thigh/R_Thigh 头部上方 OFF 米处，半径 R）。

    blender -b --factory-startup -P work/add_sphere.py -- <in.blend> <out.blend> [R=0.09] [OFF=0.03]

为什么单独一个脚本：胶囊只能沿骨轴向覆盖，髋褶在骨轴起点之外（往骨盆方向偏），
要单独一颗球。VRM 的 collider group 引用按 uuid 在加载时解析，所以同样两趟。
"""
from __future__ import annotations

import os
import sys

import addon_utils
import bpy


def _addon():
    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)


def _sb():
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    return arm.data.vrm_addon_extension.spring_bone1


def run(src, dst, r, off, bones, spec=None):
    """spec: [(r, off), ...] 多个球；给定时忽略 r/off，球名 coll_sph<i>_<bone>。"""
    bpy.ops.wm.open_mainfile(filepath=src)
    _addon()
    sb = _sb()
    src_c = next(c for c in sb.colliders if c.ui_collider_type.endswith("Sphere"))
    spec = spec or [(r, off)]
    made = []
    for bone in bones:
        for i, (rr, oo) in enumerate(spec):
            nm = "coll_sph%d_%s" % (i, bone) if spec is not None and len(spec) > 1 else "coll_hip_" + bone
            c = next((x for x in sb.colliders if x.name == nm), None)
            if c is None:
                c = sb.colliders.add()
                c.name = nm
                c.shape_type = src_c.shape_type
                c.ui_collider_type = src_c.ui_collider_type
                c.node.bone_name = bone
            c.shape.sphere.radius = rr
            c.shape.sphere.offset = (0.0, -oo, 0.0)
            made.append(nm)
    g = sb.collider_groups[0]
    have = {x.name for x in g.colliders}
    for nm in made:
        if nm not in have:
            g.colliders.add().name = nm
    bpy.ops.wm.save_as_mainfile(filepath=dst)
    print("PASS1 %s" % made)

    bpy.ops.wm.open_mainfile(filepath=dst)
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
    bpy.ops.wm.save_as_mainfile(filepath=dst)
    print("PASS2 fixed=%d refs=%s" % (fixed, [i.name for i in g.colliders]))


if __name__ == "__main__":
    a = sys.argv[sys.argv.index("--") + 1:]
    src, dst = a[0], a[1]
    R = float(a[2]) if len(a) > 2 else 0.09
    OFF = float(a[3]) if len(a) > 3 else 0.03
    spec = None
    if os.environ.get("SPHERES"):
        spec = [tuple(float(x) for x in seg.split("@")) for seg in os.environ["SPHERES"].split(",")]
    run(src, dst, R, OFF, ["L_Thigh", "R_Thigh"], spec)
