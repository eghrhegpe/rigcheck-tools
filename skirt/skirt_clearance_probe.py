"""
【DEPRECATED 口径】本脚本用 skirt_metrics.pen_of 的胶囊模型，已被 ADR-009 二十.237 证伪（rest/stride 假阳、deep_squat 低估 12.8×）。
迁移目标：BVH 体内射线（skirt_verdict.pen_bvh_mm）。
skirt_clearance_probe.py — 在「大腿骨局部系」里量裙面陷进腿肉多深（随腿一起动）

    blender -b --factory-startup -P skirt_clearance_probe.py -- <spring.blend> [DEG=45] [SPRING=1] [SETTLE=40]

为什么不用旧口径
  · 旧 POKE 在世界系按「z 带 × 方位格取 max 半径」比较：腿一抬，腿的世界 z 就变了，
    量到的是"腿伸出裙外"；collider 把裙推出去它也不会变（0.055/0.085/0.13 同值即证据）。
  · 这里把腿面和裙面都变换进**大腿骨自己的坐标系**（origin=股骨头，y=骨长方向），
    腿在骨局部系里近似刚体，可与静置剖面直接比 r。

读什么
  · rest_pen_max_mm  静置自检（口径噪声，应≈0）
  · pen_max_mm / pen_n(>2mm) / pen_area(mm·点)  保持帧的穿模深度与规模
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, math
import numpy as np

import rigcheck_util as ru  # noqa: E402
from tools.gate.units_contract import waist_z  # noqa: E402
import skirt_metrics as SM  # 共用 to_local / cyl / pen_of（原先本文件各留一份拷贝）

argv = sys.argv[sys.argv.index("--") + 1:]
src = argv[0]


def arg(name, default):
    return ru.cliop(argv, name, default, eq=True)


DEG = arg("DEG", 45.0)
SPRING = arg("SPRING", 1)
SETTLE = arg("SETTLE", 40)
SIDES = ("L_Thigh", "R_Thigh")

if SPRING:
    import addon_utils
    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
if SPRING:
    sb = arm.data.vrm_addon_extension.spring_bone1
    sb.enable_animation = True

LEGS = [n for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
SKIRTS = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
ob4 = bpy.data.objects.get("tripo_part_4")
_WZ = waist_z()
BAND = np.array([(ob4.matrix_world @ v.co).z <= _WZ for v in ob4.data.vertices]) if ob4 else None


def wverts(name, dg=None):
    from core.eval import vert_array   # 唯一实现：core/eval.py（float64 世界坐标，内部用 context depsgraph）
    return vert_array(bpy.data.objects[name])


th = arm.pose.bones["L_Thigh"]
th.rotation_mode = "XYZ"
th.rotation_euler[0] = 0.0
sc.frame_set(1)
dg = bpy.context.evaluated_depsgraph_get()
dg.update()

# ── 腿面 → 各侧骨局部系（静置取一次，之后当刚体剖面用）──
Mrest = {s: arm.matrix_world @ arm.pose.bones[s].matrix for s in SIDES}
leg_local = {s: [] for s in SIDES}
for ln in LEGS:
    w = wverts(ln, dg)
    for s in SIDES:
        lp = SM.to_local(w, Mrest[s])
        u, t_, r = SM.cyl(lp)
        near = (np.abs(u) < 0.55) & (r > 0.015) & (r < 0.13)
        if near.mean() > 0.9:
            leg_local[s].append(lp)
LEG = {s: (np.vstack(v) if v else np.zeros((0, 3))) for s, v in leg_local.items()}
for s in SIDES:
    print("CLEAR_LEG %s verts=%d" % (s, len(LEG[s])))


def skirt_world(dgx):
    a = []
    for nm in SKIRTS:
        v = wverts(nm, dgx)
        if nm == "tripo_part_4" and BAND is not None:
            v = v[BAND]
        a.append(v)
    return np.vstack(a)





sk_rest = skirt_world(dg)
base = np.zeros(len(sk_rest))
for s in SIDES:
    base = np.maximum(base, SM.pen_of(SM.to_local(sk_rest, Mrest[s]), LEG[s]))
B = base[base > 0.002]
print("CLEAR rest_pen_max_mm=%.2f rest_n=%d" % ((B.max() * 1000 if len(B) else 0.0), len(B)))

# ── 抬腿到 DEG，让弹簧跑 SETTLE 帧 ──
th.rotation_euler[0] = math.radians(DEG)
for f in range(1, 34 + SETTLE + 1):
    sc.frame_set(f)
dg.update()
sk = skirt_world(dg)
pen = np.zeros(len(sk))
for s in SIDES:
    Mh = arm.matrix_world @ arm.pose.bones[s].matrix
    pen = np.maximum(pen, SM.pen_of(SM.to_local(sk, Mh), LEG[s]))
P = pen[pen > 0.002]
NP = os.environ.get("TOP", "0") == "1"
if NP and len(P):
    idx = np.argsort(-pen)[:8]
    for i in idx:
        print("CLEAR_TOP i=%d pen=%.2fmm  z=%.3f  r=%.3f  az=%.0f"
              % (i, pen[i] * 1000, sk[i, 2], np.hypot(sk[i, 0], sk[i, 1]),
                 (math.degrees(math.atan2(sk[i, 1], sk[i, 0])) + 360) % 360))
print("CLEAR deg=%.0f spring=%d pen_max_mm=%.2f pen_n=%d pen_area=%.1fmm"
      % (DEG, SPRING, (P.max() * 1000 if len(P) else 0.0), len(P), P.sum() * 1000))
