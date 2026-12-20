"""逐帧穿深基线：脚本驱动单腿摆动，不依赖 action（求解期的同款做法）。

用途：在没有动画的求解工作件上跑「原网格、无修复、有姿态」的逐帧穿深曲线，
作为跨版本（_skirt / _v2_skirt / _mb_skirt …）对照的同一把尺。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_pose_frames.py -- <tag> \
      [--objs cloth_long] [--legs leg_L,leg_R] [--legbones DEF-thigh.L,DEF-shin.L,...] \
      [--bone DEF-thigh.L] [--angle 45] [--axis world_y|lat|up] \
      [--axis2 lat|world_y|up] [--angle2 20] [--follow static|bone_follow]

`--axis` 说明（2026-12-14 查出来的坑）：
  默认 `world_y` 沿世界 -Y（= 角色正前方是 +Y）转，几何上是**外展**（侧抬腿）——
  历史矩阵的 20/35/50 全是这个轴，当年却被标成 hip_flexion。
  `lat` 沿世界 X（左右髋连线）转，才是**屈曲**（前后摆腿）。
  `up` 沿 Z 转 = 内旋/外旋（方向向量上退化，只能近似）。
  轴进协议：换轴 = 换 motion_family = 换 protocol_id，读数不许跨轴比较。

`--follow` 说明（2026-12-14 裁决 P1）：
  默认 `static` = 历史口径：只转大腿，裙骨一动不动（88% 裙摆冻结）。
  `bone_follow` = 转完大腿后调 `skirt_follow.apply`，把腿的旋转确定性分发到 8 列裙骨。
  follow_mode 与 follow_config_id 必须进协议：两者读数不是同一种工况。

输出: DEP f depth n（60 帧）+ dep_<tag>.json
"""
import json
import math
import os
import sys

import bpy
from mathutils import Quaternion, Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import skirt_pen_fix_lib as L  # noqa: E402
from skirt_name_override import apply as apply_names, parse_argv, split_names  # noqa: E402
from skirt_guard import measure_guard  # noqa: E402
import skirt_follow as FOLLOW  # noqa: E402
from core.dep_meta import rest_and_edge_hashes, write_dep  # noqa: E402  （2026-12-20 下沉 core）

ARGV = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OPTS, _tag, KV = parse_argv(ARGV, ("--objs", "--legs", "--legbones", "--bone", "--angle", "--axis",
                                   "--axis2", "--angle2", "--follow"))
TAG = _tag or "x"
TH = float(KV.get("THRESH", 1.0))
BONE = OPTS["--bone"] or "DEF-thigh.L"
ANGLE = float(OPTS["--angle"]) if OPTS["--angle"] else 45.0
AXIS_NAME = OPTS["--axis"] or "world_y"
AXIS_WORLD = {"world_y": (0.0, -1.0, 0.0),    # 兼容历史：右侧几何上是**内收**，左侧是外展
              "lat": (1.0, 0.0, 0.0),         # 屈曲（左右髋连线）
              "up": (0.0, 0.0, 1.0),          # 内旋（近似）
              "abduct": None}                 # 外展：按驱动骨侧别镜像（见下），右侧 +Y / 左侧 -Y
if AXIS_NAME not in AXIS_WORLD:
    print("BAD_AXIS %s（只收 world_y / lat / up / abduct）" % AXIS_NAME)
    sys.exit(2)
AXIS2_NAME = OPTS["--axis2"] or None
ANGLE2 = float(OPTS["--angle2"]) if OPTS["--angle2"] else 0.0
if AXIS2_NAME and AXIS2_NAME not in AXIS_WORLD:
    print("BAD_AXIS2 %s" % AXIS2_NAME)
    sys.exit(2)
if AXIS2_NAME and ANGLE2 == 0.0:
    print("BAD_COMBINED 指定 --axis2 却给 --angle2 0：组合运动必须有第二个角度")
    sys.exit(2)

FOLLOW_MODE = OPTS["--follow"] or "static"
if FOLLOW_MODE not in ("static", "bone_follow"):
    print("BAD_FOLLOW %s（只收 static / bone_follow）" % FOLLOW_MODE)
    sys.exit(2)

if OPTS["--objs"]:
    _sk, _lg, _lb = split_names(OPTS)
    chain, cand = apply_names(L, bpy, _sk, _lg, _lb or None)
else:
    chain = [pb.name for pb in L.CHAIN]
    cand = [len(c) for _, c in L.CAND]

_ok, _why = measure_guard(chain, cand)
if not _ok:
    print("NO_MEASURE reason=%s arm=%s n_bones=%d" % (_why, L.arm.name, len(L.arm.pose.bones)))
    sys.exit(2)

pb = L.arm.pose.bones[BONE]
pb.rotation_mode = "QUATERNION"
_M = (L.arm.matrix_world @ L.arm.data.bones[BONE].matrix_local).to_3x3()
def _world_axis(name, bone):
    """轴名 → 世界方向。abduct 按驱动骨侧别镜像（右 +Y / 左 -Y），其余是固定向量。"""
    v = AXIS_WORLD[name]
    if v is not None:
        return v
    return (0.0, 1.0, 0.0) if bone.endswith(".R") else (0.0, -1.0, 0.0)


_axw = _world_axis(AXIS_NAME, BONE)
HIP_AX = (_M.inverted() @ Vector(_axw)).normalized()

KEYS = [(1, 0.0), (12, 0.0), (34, ANGLE), (52, ANGLE), (60, 0.0)]
# 第二轴用同一时间曲线：两条轴同时到达、同时回落（组合运动，不是先后两段）
AX2 = None
if AXIS2_NAME:
    AX2 = (_M.inverted() @ Vector(_world_axis(AXIS2_NAME, BONE))).normalized()


def angle_at(f):
    for (f0, a0), (f1, a1) in zip(KEYS, KEYS[1:]):
        if f0 <= f <= f1:
            return a0 + (a1 - a0) * (f - f0) / float(f1 - f0)
    return KEYS[-1][1]


rows = []
for f in range(1, 61):
    q = Quaternion(HIP_AX, math.radians(angle_at(f)))
    if AX2 is not None:                      # 先主后次：q = q2 @ q1，顺序进协议
        q = Quaternion(AX2, math.radians(angle_at(f) * ANGLE2 / ANGLE if ANGLE else 0.0)) @ q
    pb.rotation_quaternion = q
    bpy.context.view_layer.update()
    if FOLLOW_MODE == "bone_follow":
        FOLLOW.apply(L.arm)
        bpy.context.view_layer.update()
    skirt, legs = L.snap()
    ds = L.depths(skirt, legs)
    mx = max((d.max() if len(d) else 0.0) for d in ds)
    n = sum(int((d > TH).sum()) for d in ds)
    rows.append({"f": f, "depth": round(float(mx), 3), "n": int(n)})
    print("DEP %d %.3f %d" % (f, mx, n))
_rest_sha, _edge_sha = rest_and_edge_hashes(L.SKIRT_OBJS, L.arm)
write_dep(
    rows, "dep_%s.json" % TAG,
    rest_sha=_rest_sha, edge_set_sha=_edge_sha, unit="mm",
    stat={"frames": len(rows), "nonzero_frames": sum(1 for r in rows if r["n"] > 0),
          "depth_max": max(r["depth"] for r in rows), "threshold_mm": TH},
    sample={"frames": [1, 60], "stride": 1, "space": "object_local",
            "condition": {"kind": "posed_swing", "axis": AXIS_NAME, "angle": ANGLE,
                          "axis2": AXIS2_NAME, "angle2": ANGLE2,
                          "follow": FOLLOW_MODE, "follow_config": FOLLOW.config_id()}},
)
print("DEPJSON dep_%s.json (+meta rest=%s edge=%s)" % (TAG, _rest_sha[:12], _edge_sha[:12]))
print("FOLLOW mode=%s config=%s" % (FOLLOW_MODE, FOLLOW.config_id()))
print("PEAK max=%.2fmm f=%d axis=%s angle=%.1f axis2=%s angle2=%.1f" % (
    max(r["depth"] for r in rows), max(rows, key=lambda r: r["depth"])["f"],
    AXIS_NAME, ANGLE, AXIS2_NAME or "-", ANGLE2))
