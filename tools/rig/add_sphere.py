"""在指定骨上补一个球碰撞体（默认髋褶：L_Thigh/R_Thigh 头部上方 OFF 米处，半径 R）。

    blender -b --factory-startup -P work/add_sphere.py -- <in.blend> <out.blend> [R=0.09] [OFF=0.03]

为什么单独一个脚本：胶囊只能沿骨轴向覆盖，髋褶在骨轴起点之外（往骨盆方向偏），
要单独一颗球。VRM 的 collider group 引用按 uuid 在加载时解析，所以同样两趟。
"""
from __future__ import annotations

import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.vrm_spring import enable_vrm_addon, spring_bone1, relink_collider_uuids  # noqa: E402



def _fail(msg):
    print(msg, file=sys.stderr)
    raise SystemExit(2)

def run(src, dst, r, off, bones, spec=None):
    """spec: [(r, off), ...] 多个球；给定时忽略 r/off，球名 coll_sph<i>_<bone>。"""
    bpy.ops.wm.open_mainfile(filepath=src)
    enable_vrm_addon()
    sb = spring_bone1()
    if sb is None:
        _fail("add_sphere: 未取到 VRM spring bone 设置（VRM addon 未启用/场景无 VRM）")
    arm_bones = set()
    for arm in bpy.data.objects:
        if arm.type == "ARMATURE":
            arm_bones.update(b.name for b in arm.data.bones)
    missing = [b for b in bones if b not in arm_bones]
    if missing:
        _fail("add_sphere: 目标骨不存在于任何 ARMATURE：%s" % missing)
    src_c = next((c for c in sb.colliders if c.ui_collider_type.endswith("Sphere")), None)
    if src_c is None:
        _fail("add_sphere: 没有可参照的 Sphere collider，无法确定 shape 模板")
    if not sb.collider_groups:
        _fail("add_sphere: 没有 collider group，无法挂接新碰撞体")
    spec = spec or [(r, off)]
    for rr, oo in spec:
        if rr <= 0:
            _fail("add_sphere: 球半径必须 > 0（得到 %r）" % (rr,))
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

    relink_collider_uuids(dst)


if __name__ == "__main__":
    a = _argv()
    src, dst = a[0], a[1]
    R = float(a[2]) if len(a) > 2 else 0.09
    OFF = float(a[3]) if len(a) > 3 else 0.03
    spec = None
    if os.environ.get("SPHERES"):
        spec = [tuple(float(x) for x in seg.split("@")) for seg in os.environ["SPHERES"].split(",")]
    run(src, dst, R, OFF, ["L_Thigh", "R_Thigh"], spec)
