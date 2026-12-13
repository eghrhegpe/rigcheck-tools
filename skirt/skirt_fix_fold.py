"""skirt_fix_fold.py — 前片扇区翻折扫描（90° 档的“整体翻上去”假设）

    blender -b <in.blend> --factory-startup -P skirt/skirt_fix_fold.py -- <DEG> [VIEWS=0]

对前侧裙链整体绕世界 −Y 轴（髋轴）旋转 θ，扫描 θ，打印穿深/点数/撕边。
不做逐点修补 —— 测的是「一次 1-DOF 的整体翻折能把穿透压到多少」。
"""
import math
import os
import sys

import addon_utils
import bpy
import numpy as np
from mathutils import Quaternion, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

argv = sys.argv[sys.argv.index("--") + 1:]
DEG = float(argv[0]) if argv else 90.0
THRESH = float(os.environ.get("THRESH", "1.0"))

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
import skirt_pen_fix_lib as L  # noqa: E402

sc = bpy.context.scene
arm = L.arm
KEYS = [(1, 0.0), (12, 0.0), (34, DEG), (52, DEG), (60, 0.0)]
TH = arm.pose.bones["L_Thigh"]
TH.rotation_mode = "QUATERNION"
_M = (arm.matrix_world @ arm.data.bones["L_Thigh"].matrix_local).to_3x3()
HIP_AX = (_M.inverted() @ Vector((0, -1, 0))).normalized()

if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
try:
    arm.data.vrm_addon_extension.spring_bone1.enable_animation = False
except Exception:
    pass

CHAIN = [pb for pb in arm.pose.bones if pb.name.startswith("SKIRT-") and pb.name != "SKIRT-ROOT"]
for pb in CHAIN:
    pb.rotation_mode = "QUATERNION"

# 前侧链：链根 head.x 大于门限
FRONT = []
for pb in CHAIN:
    if pb.name.endswith("-0"):
        h = arm.matrix_world @ pb.head
        if h.x > 0.035:
            FRONT.append(pb.name)
print("FOLD front_chains", sorted(FRONT), flush=True)

W_AX = Vector((0, -1, 0))   # 世界 −Y：把前片往上抬


def set_thigh(f):
    ang = KEYS[-1][1]
    for (f0, a0), (f1, a1) in zip(KEYS, KEYS[1:]):
        if f0 <= f <= f1:
            ang = a0 + (a1 - a0) * (f - f0) / float(f1 - f0)
            break
    TH.rotation_quaternion = Quaternion(HIP_AX, math.radians(ang))


def apply(theta_deg, falloff=1.0):
    for nm in FRONT:
        pb = arm.pose.bones[nm]
        # 世界轴 → 该骨局部轴
        M = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
        ax = (M.inverted() @ W_AX).normalized()
        a = math.radians(theta_deg) * falloff
        pb.rotation_quaternion = Quaternion(ax, a)


set_thigh(38)
bpy.context.view_layer.update()
EIDX = [np.array([list(e.vertices) for e in ob.data.edges], dtype=np.int64) for ob in L.SKIRT_OBJS]
REST = [np.array([(ob.matrix_world @ v.co)[:] for v in ob.data.vertices]) for ob in L.SKIRT_OBJS]

for variant, fall in (("all3", 1.0),):
    for th in list(range(0, 76, 5)) + list(range(-5, -76, -5)):
        apply(th, 1.0 if variant == "all3" else 1.0)
        if variant == "top_only":
            for nm in FRONT:
                pb = arm.pose.bones[nm]
                if not nm.endswith("-0"):
                    pb.rotation_quaternion = Quaternion((1, 0, 0, 0))
        bpy.context.view_layer.update()
        skirt, legs = L.snap()
        ds = L.depths(skirt, legs)
        mx = max((d.max() if len(d) else 0) for d in ds)
        n = sum(int((d > THRESH).sum()) for d in ds)
        st = 1.0
        for k, ob in enumerate(L.SKIRT_OBJS):
            V = skirt[k]
            e = EIDX[k]
            l0 = np.linalg.norm(REST[k][e[:, 0]] - REST[k][e[:, 1]], axis=1)
            l1 = np.linalg.norm(V[e[:, 0]] - V[e[:, 1]], axis=1)
            r = np.where(l0 > 1e-6, l1 / np.maximum(l0, 1e-6), 1.0)
            st = max(st, float(r.max()))
        print("FOLD %-9s theta=%2d  max=%5.2fmm  n=%3d  stretch=%.2fx"
              % (variant, th, mx, n, st), flush=True)
