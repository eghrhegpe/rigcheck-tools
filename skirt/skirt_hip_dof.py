"""skirt_hip_dof.py — 髋关节自由度实测：一条动画里大腿到底用了屈曲/外展/内旋多少度

    blender -b --factory-startup -P skirt/skirt_hip_dof.py -- <fbx|blend> [--out r.json]

为什么要有（2026-12-14 第三轮 P3）：PenGate 矩阵只采样了 hip_flexion（单骨铰链 20/35/50°），
但「要不要把 hip_abduction / hip_rotation 纳入标定」不能凭猜——得看实际动画用了多少。
本脚本量的是**姿态骨向量相对 rest 的偏转**，再按髋部坐标系拆成三轴：

  flex   绕「左右髋连线」的屈曲（前后摆腿）
  abduct 绕「前方」的外展（侧抬腿）
  twist  绕「竖直」的内旋/外旋

坐标系由 rest 骨架自身定义（左右髋连线为侧向轴，双腿 rest 方向均值为竖直轴），
所以同一动作在不同骨架上给同样的角度读数。输出每片段每侧 range 与绝对值峰值。

口径限制：
  - 只量髋（大腿）一个关节，膝/踝不在此件；
  - 角度是方向偏转，不含骨长/位移；扭转分量在方向向量上退化，只能近似；
  - 多 action 文件逐 action 输出，不混合。
"""
import argparse
import json
import math
import sys

import os as _rjo
sys.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
import bpy
from proc_io import write_json  # noqa: E402


def _rest_vec(b):
    return (b.tail_local - b.head_local).normalized()


def _axes(L, R):
    lat = (L.head_local - R.head_local)
    lat.z = 0.0
    if lat.length < 1e-6:
        raise RuntimeError("左右髋连线退化：骨架不是直立双足")
    lat.normalize()
    up = (_rest_vec(L) + _rest_vec(R)).normalized()
    fwd = up.cross(lat)
    fwd.normalize()
    return lat, fwd, up


def _decompose(v_rest, v_pose, lat, fwd, up):
    a = v_rest.normalized()
    b = v_pose.normalized()
    ang = math.degrees(math.acos(max(-1.0, min(1.0, a.dot(b)))))
    ax = a.cross(b)
    if ax.length < 1e-9:
        return ang, 0.0, 0.0, 0.0
    ax.normalize()
    return ang, ang * ax.dot(lat), ang * ax.dot(fwd), ang * ax.dot(up)


def measure(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.lower().endswith((".fbx",)):
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        bpy.ops.wm.open_mainfile(filepath=path)
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm is None:
        raise RuntimeError("NOARM: 文件里没有骨架")
    L = arm.data.bones.get("L_Thigh") or arm.data.bones.get("DEF-thigh.L")
    R = arm.data.bones.get("R_Thigh") or arm.data.bones.get("DEF-thigh.R")
    if not (L and R):
        raise RuntimeError("NOBONE: 找不到 L_Thigh/R_Thigh 或 DEF-thigh.L/R")
    lat, fwd, up = _axes(L, R)
    if arm.animation_data is None:
        arm.animation_data_create()
    acts = list(bpy.data.actions) or [None]
    clips = {}
    for act in acts:
        arm.animation_data.action = act
        span = act.frame_range if act else (1, 60)
        f0, f1 = int(round(span[0])), int(round(span[1]))
        rows = []
        for f in range(f0, f1 + 1):
            bpy.context.scene.frame_set(f)
            row = {}
            for side, b in (("L", L), ("R", R)):
                pb = arm.pose.bones.get(b.name)
                total, flex, abduct, twist = _decompose(_rest_vec(b), pb.tail - pb.head, lat, fwd, up)
                row[side] = {"total": round(total, 1), "flex": round(flex, 1),
                             "abduct": round(abduct, 1), "twist": round(twist, 1)}
            rows.append(row)
        if not rows:
            continue
        name = act.name if act else "noaction"
        clips[name] = {
            "frames": [f0, f1],
            "n": len(rows),
            "range": {s: {k: [min(r[s][k] for r in rows), max(r[s][k] for r in rows)]
                          for k in ("total", "flex", "abduct", "twist")} for s in ("L", "R")},
            "max_flex_abs": round(max(abs(r[s]["flex"]) for r in rows for s in ("L", "R")), 1),
            "max_abduct_abs": round(max(abs(r[s]["abduct"]) for r in rows for s in ("L", "R")), 1),
            "max_twist_abs": round(max(abs(r[s]["twist"]) for r in rows for s in ("L", "R")), 1),
        }
    return {"src": path, "clips": clips}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--out", default=None)
    a = ap.parse_args(argv if argv is not None else sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
    rep = measure(a.src)
    print("HIPDOF " + json.dumps(rep, ensure_ascii=False))
    if a.out:
        write_json(a.out, rep, indent=1)
        print("HIPDOFJSON %s" % a.out)
    return 0


if __name__ == "__main__":
    main()
