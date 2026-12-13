"""裙键前移（anticipation）：把裙骨键值整体提前 k 帧，让裙比腿"先抬到位"。

用法: blender -b <blend> --factory-startup -P skirt/skirt_key_shift.py -- <out.blend> <k> [F0] [F1]

对 f ∈ [F0, F1-k]：key(f) ← orig(f+k)；f > F1-k 保持原值（保持段常量，等价）。
只动裙骨（SKIRT-k-j），腿/腰/根不动 —— 属于"只改烘焙动作键值"的允许范围。
"""
import sys

import bpy

A = sys.argv[sys.argv.index("--") + 1:]
OUT, K = A[0], float(A[1])
F0 = int(A[2]) if len(A) > 2 else 24
F1 = int(A[3]) if len(A) > 3 else 52
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
sc = bpy.context.scene
BONES = [b for b in ["SKIRT-%d-%d" % (k, j) for k in range(8) for j in range(3)] if b in arm.pose.bones]

src = {}
for f in range(F0, F1 + 1):
    sc.frame_set(f)
    src[f] = {b: (arm.pose.bones[b].rotation_quaternion.copy(), arm.pose.bones[b].location.copy()) for b in BONES}

import math

for f in range(F0, F1 - int(math.ceil(K)) + 1):
    sc.frame_set(f)
    s_ = f + K
    i0 = int(math.floor(s_))
    fr_ = s_ - i0
    i1 = min(i0 + 1, F1)
    for b in BONES:
        q0, l0 = src[i0][b]
        q1, l1 = src[i1][b]
        arm.pose.bones[b].rotation_quaternion = q0.slerp(q1, fr_)
        arm.pose.bones[b].location = l0.lerp(l1, fr_)
        arm.pose.bones[b].keyframe_insert("rotation_quaternion", frame=f)
        arm.pose.bones[b].keyframe_insert("location", frame=f)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("KEYSHIFT", OUT, "k", K, flush=True)
