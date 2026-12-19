"""正例夹具：造一件「分件对象 + SKIRT- 骨链 + 权重/z 带齐全」的假资产，验证 measure_guard 放行。

注意：这是构造出来的等价夹具，不是鞍马小春私服那件真资产。
真资产的正例只能在持有该资产的机器上验；这里只证明守卫不会把「能量的」误判成 NO_MEASURE。

用法：blender -b --factory-startup -P tests/skirt_guard_positive.py
"""
import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skirt"))
bpy.ops.wm.read_factory_settings(use_empty=True)

ARM_BONES = (
    "SKIRT-ROOT", "SKIRT-1", "SKIRT-2",
    "L_Thigh", "L_ThighTwist01", "L_ThighTwist02", "L_CalfTwist01", "L_CalfTwist02",
)
if os.environ.get("SKIRT_FIX_BROKEN") == "1":
    # 反证用：抽掉裙骨链，其余不变
    ARM_BONES = tuple(b for b in ARM_BONES if not b.startswith("SKIRT-"))
ad = bpy.data.armatures.new("RIG")
rig = bpy.data.objects.new("RIG", ad)
bpy.context.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
for nm in ARM_BONES:
    eb = ad.edit_bones.new(nm)
    eb.head = (0.0, 0.0, 0.6)
    eb.tail = (0.0, 0.0, 0.5)
bpy.ops.object.mode_set(mode="OBJECT")


def quad(name, z):
    me = bpy.data.meshes.new(name)
    me.from_pydata(
        [(0.0, 0.0, z), (0.1, 0.0, z), (0.1, 0.1, z), (0.0, 0.1, z)],
        [],
        [(0, 1, 2, 3)],
    )
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    vg = ob.vertex_groups.new(name="SKIRT-1")
    vg.add(list(range(4)), 1.0, "REPLACE")
    return ob


quad("tripo_part_7", 0.30)
quad("tripo_part_4", 0.35)
for n in ("tripo_part_1", "tripo_part_2"):
    me = bpy.data.meshes.new(n)
    me.from_pydata([(0.0, 0.0, 0.0), (0.05, 0.0, 0.0), (0.0, 0.05, 0.0)], [], [(0, 1, 2)])
    me.update()
    ob = bpy.data.objects.new(n, me)
    bpy.context.collection.objects.link(ob)

from skirt_pen_fix_lib import CAND, CHAIN, SKIRT_OBJS, arm  # noqa: E402
from skirt_guard import measure_guard  # noqa: E402

chain = [pb.name for pb in CHAIN]
cand = [len(c) for _, c in CAND]
print("FIXTURE arm=%s chain=%d cand=%s" % (arm.name, len(chain), cand))
ok, why = measure_guard(chain, cand)
print("GUARD ok=%s reason=%s" % (ok, why))
if not ok:
    print("FAIL_POSITIVE guard rejected a measurable scene: %s" % why)
    sys.exit(1)
print("PASS_POSITIVE")
