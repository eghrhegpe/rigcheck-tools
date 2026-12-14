"""skirt_pen_fix_lib.py — 裙穿透量测的场景 bootstrap（几何核在 `skirt_pen_core`）

给 `import skirt_pen_fix_lib as L` 的 8 个件用：
`L.arm` / `L.CHAIN` / `L.CAND` / `L.SKIRT_OBJS` / `L.snap()` / `L.depths(skirt, legs)`。

几何（腿闭合体 / 三轴射线 / 径向 / 髋平面）只在 `skirt_pen_core` 一处实现；
本文件只负责把**当前场景**的骨、对象、候选顶点接上。import 时会读场景，
场景里必须有 ARMATURE——这是历史口径，`skirt_fix_verify` 等验收件依赖它。
"""
import os, sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bpy
import numpy as np

import skirt_pen_core as core
import skirt_thresholds as TH

WELD = float(os.environ.get("WELD", str(core.WELD_DEFAULT)))
# 穿透门（mm）：数值来自 `configs/skirt_pen_gate.json`（缺键抛错，不写代码默认值）。
# 环境变量 PEN_THRESH_MM 仍是显式覆盖口，只用于临时试验；不设时读配置。
_pen = TH.pen_gate()
THRESH = float(os.environ["PEN_THRESH_MM"]) if os.environ.get("PEN_THRESH_MM") else _pen.max_mm
PEN_GATE = _pen

DEG = 90.0
AXIS = 'hip'
MEASURE = 0
sc = bpy.context.scene
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")

SKIRT_OBJS = [bpy.data.objects[n] for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
LEG_OBJS = [bpy.data.objects[n] for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
BAND_Z = 0.545

sc.frame_start, sc.frame_end = 1, 60

# 裙骨关节（不含 SKIRT-ROOT）
CHAIN = [pb for pb in arm.pose.bones if pb.name.startswith("SKIRT-") and pb.name != "SKIRT-ROOT"]
for pb in CHAIN:
    pb.rotation_mode = "QUATERNION"

# 顶点 → 主导裙骨（一次性）
GRP = core.bone_vertex_table(SKIRT_OBJS, [pb.name for pb in CHAIN])
CAND = core.candidate_table(SKIRT_OBJS, GRP)

LEGNAMES = ["L_Thigh", "L_ThighTwist01", "L_ThighTwist02", "L_CalfTwist01", "L_CalfTwist02"]


def leg_segments():
    return core.leg_segments(arm, LEGNAMES)


def radial_dir(p, segs):
    return core.radial_dir(p, segs)


def snap():
    return core.snap(SKIRT_OBJS), core.legs_snapshot(LEG_OBJS)


def depths(skirt, legs):
    return core.depths(CAND, skirt, legs, arm, LEGNAMES, WELD)


def report(tag, ds):
    return core.report(tag, ds, THRESH)


def measure(thresh):
    """当前帧的 (最大穿深, 超阈点数)。

    `thresh` 是「算超阈」的计数线（不是验收门；验收门在 PenGate/PEN_GATE）。
    阈值必传——三个实验件（budget_sweep / temporal_reconcile / 旧副本）各抄过一份，
    默认值一隐，谁也不知道对方按什么数数。
    """
    bpy.context.view_layer.update()
    skirt, legs = snap()
    ds = depths(skirt, legs)
    mx = max((d.max() if len(d) else 0.0) for d in ds)
    n = sum(int((d > thresh).sum()) for d in ds)
    return mx, n


# 旧名下划线名的别名（历史调用方可能按 `L._closed_tree` / `L._depth` 取）
def _closed_tree(vi, fi, h, d):
    return core.closed_tree(vi, fi, h, d, WELD)


_depth = core.depth
