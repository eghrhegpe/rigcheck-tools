"""跨帧搬运裙骨键值（诊断用）：把 src 帧的裙骨 q/l 拷到 dst 帧。

用法: blender -b <blend> --factory-startup -P skirt/skirt_copy_keys.py -- <out.blend> <src> <dst>
用途：证明"穿透随 (腿角, 裙键) 配对变化"，而不是随腿的角速度变化。
"""
import sys

import bpy

A = sys.argv[sys.argv.index("--") + 1:]
OUT, SRC, DST = A[0], int(A[1]), int(A[2])
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
sc = bpy.context.scene
BONES = [b for b in ["SKIRT-%d-%d" % (k, j) for k in range(8) for j in range(3)] if b in arm.pose.bones]

sc.frame_set(SRC)
vals = {b: (arm.pose.bones[b].rotation_quaternion.copy(), arm.pose.bones[b].location.copy()) for b in BONES}
sc.frame_set(DST)
for b in BONES:
    arm.pose.bones[b].rotation_quaternion = vals[b][0]
    arm.pose.bones[b].location = vals[b][1]
    arm.pose.bones[b].keyframe_insert("rotation_quaternion", frame=DST)
    arm.pose.bones[b].keyframe_insert("location", frame=DST)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("COPYKEYS", OUT, "src", SRC, "->", DST, flush=True)
