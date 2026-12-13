"""抬腿时序 A/B：只改 L_Thigh 的屈曲角速度曲线，几何/权重/裙骨键全部不动。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_leg_timing.py -- \
      <out.blend> <mode> [params]

mode:
  pow <e>            r(f) = t^e            （e>1 = 前段慢、后段快）
  pw  <knee> <s>     [12,<knee>] 速率 s 倍、[knee,34] 补偿回峰值
  注意：f12 起坡、f34 达峰值（原曲线为 2.73°/帧 恒定），f>34 保持 60°

做法：取 L_Thigh 局部旋转在峰值帧的轴，逐帧按新 r(f) 重建四元数，
      角度 = 峰值角 × r(f)。父链（Hip/Pelvis）不动。
"""
import math
import sys

import bpy
from mathutils import Quaternion

A = sys.argv[sys.argv.index("--") + 1:]
OUT, MODE = A[0], A[1]
FS, FP = 12.0, 34.0

arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
sc = bpy.context.scene
pb = arm.pose.bones["L_Thigh"]

sc.frame_set(int(FP))
q_peak = pb.rotation_quaternion.copy()
axis, ang_peak = q_peak.to_axis_angle()
print("TIMING axis=(%.3f,%.3f,%.3f) peak=%.2fdeg" % (*axis, math.degrees(ang_peak)), flush=True)

if MODE == "pow":
    e = float(A[2])
    r = lambda f: min(1.0, ((f - FS) / (FP - FS)) ** e) if f > FS else 0.0  # noqa: E731
elif MODE == "pw":
    knee, s = float(A[2]), float(A[3])
    def r(f):
        if f <= FS:
            return 0.0
        if f >= FP:
            return 1.0
        t = (f - FS) / (FP - FS)
        if f <= knee:
            tk = (knee - FS) / (FP - FS)
            return t * s
        rk = tk * s
        return rk + (1 - rk) * (f - knee) / (FP - knee)
else:
    raise SystemExit("bad mode")

print("TIMING r@24=%.3f r@27=%.3f r@28=%.3f r@30=%.3f r@32=%.3f"
      % (r(24), r(27), r(28), r(30), r(32)), flush=True)

# 只写 f<34 的帧；f>=34 保持原值（峰值与保持段不动）
for f in range(1, 35):
    sc.frame_set(f)
    a = ang_peak * r(f)
    pb.rotation_quaternion = Quaternion(axis, a)
    pb.keyframe_insert("rotation_quaternion", frame=f)
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("TIMING_SAVED", OUT, flush=True)
