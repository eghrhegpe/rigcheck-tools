# -*- coding: utf-8 -*-
"""test_joints_from_skeleton.py — joints_from_skeleton 纯逻辑单测（系统 python 直接跑，不需要 bpy）

钉住三件容易错、错了很贵的事：
  1. 骨名 → canonical 关节的对应（子骨 head；head_tip=Head.tail）；
  2. Kabsch 能精确复原已知刚体变换；
  3. finalize：head_tip 用网格顶 z2；joints 值做 rz180（x/y 反号、z 不变）。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
import joints_from_skeleton_core as core  # noqa: E402

OK, BAD = 0, []


def check(name, cond, detail=""):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append((name, detail))


# ── 1. build_raw 骨名映射 ─────────────────────────────────────────────
def _mirror(left):
    return (-left[0], left[1], left[2])


L = {
    "Upperarm": (0.05, 0.06, 0.76),
    "Forearm": (0.09, 0.12, 0.75),
    "Hand_h": (0.12, 0.18, 0.74),
    "Hand_t": (0.13, 0.22, 0.74),
    "Thigh": (0.04, 0.00, 0.50),
    "Calf": (0.04, 0.00, 0.30),
    "Foot": (0.04, 0.00, 0.02),
}


def bone(name, head, tail):
    return {"head": head, "tail": tail}


bones = {
    "Pelvis": bone("Pelvis", (0, 0, 0.50), (0, 0, 0.55)),
    "NeckTwist01": bone("NeckTwist01", (0, 0, 0.75), (0, 0, 0.78)),
    "Head": bone("Head", (0, 0, 0.78), (0, 0, 0.81)),
    "L_Upperarm": bone("L_Upperarm", L["Upperarm"], (0, 0, 0)),
    "L_Forearm": bone("L_Forearm", L["Forearm"], (0, 0, 0)),
    "L_Hand": bone("L_Hand", L["Hand_h"], L["Hand_t"]),
    "L_Thigh": bone("L_Thigh", L["Thigh"], (0, 0, 0)),
    "L_Calf": bone("L_Calf", L["Calf"], (0, 0, 0)),
    "L_Foot": bone("L_Foot", L["Foot"], (0, 0, 0)),
    "R_Upperarm": bone("R_Upperarm", _mirror(L["Upperarm"]), (0, 0, 0)),
    "R_Forearm": bone("R_Forearm", _mirror(L["Forearm"]), (0, 0, 0)),
    "R_Hand": bone("R_Hand", _mirror(L["Hand_h"]), _mirror(L["Hand_t"])),
    "R_Thigh": bone("R_Thigh", _mirror(L["Thigh"]), (0, 0, 0)),
    "R_Calf": bone("R_Calf", _mirror(L["Calf"]), (0, 0, 0)),
    "R_Foot": bone("R_Foot", _mirror(L["Foot"]), (0, 0, 0)),
}

raw = core.build_raw(bones)
check("build_raw 出 17 关节", len(raw) == 17, str(len(raw)))
check("pelvis = Pelvis.head", np.allclose(raw["pelvis"], (0, 0, 0.50)))
check("neck = NeckTwist01.head", np.allclose(raw["neck"], (0, 0, 0.75)))
check("head_tip = Head.tail", np.allclose(raw["head_tip"], (0, 0, 0.81)))
check("left_shoulder = L_Upperarm.head", np.allclose(raw["left_shoulder"], L["Upperarm"]))
check("left_elbow = L_Forearm.head", np.allclose(raw["left_elbow"], L["Forearm"]))
check("left_wrist = L_Hand.head", np.allclose(raw["left_wrist"], L["Hand_h"]))
check("left_hand_tip = L_Hand.tail", np.allclose(raw["left_hand_tip"], L["Hand_t"]))
check("left_knee = L_Calf.head", np.allclose(raw["left_knee"], L["Calf"]))
check("left_ankle = L_Foot.head", np.allclose(raw["left_ankle"], L["Foot"]))
check("right_shoulder 镜像", np.allclose(raw["right_shoulder"], _mirror(L["Upperarm"])))

# 缺臂骨时应能回退到 Arm / Shoulder 别名
bones_alias = dict(bones)
del bones_alias["L_Upperarm"]
bones_alias["L_Arm"] = bone("L_Arm", L["Upperarm"], (0, 0, 0))
check("骨名别名 L_Arm 回退可解析",
      np.allclose(core.build_raw(bones_alias)["left_shoulder"], L["Upperarm"]))

# ── 2. Kabsch 复原已知刚体 ────────────────────────────────────────────
ang = np.radians(37.0)
Rtrue = np.array([[np.cos(ang), -np.sin(ang), 0.0],
                  [np.sin(ang), np.cos(ang), 0.0],
                  [0.0, 0.0, 1.0]])
ttrue = np.array([0.1, -0.2, 0.3])
P = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1], [1, 1, 1], [0.3, -0.4, 0.9]], float)
Q = P @ Rtrue.T + ttrue
R, t = core.kabsch(P, Q)
check("kabsch 复原 R", np.allclose(R, Rtrue, atol=1e-9), str(R.tolist()))
check("kabsch 复原 t", np.allclose(t, ttrue, atol=1e-9), str(t.tolist()))

# ── 3. finalize：head_tip 用 z2；值做 rz180 ─────────────────────────
stageA = {k: np.asarray(v, dtype=float) for k, v in raw.items()}
joints, sa = core.finalize(stageA, z2=1.0)
check("head_tip.z 覆盖为 z2", abs(sa["head_tip"][2] - 1.0) < 1e-9, str(sa["head_tip"].tolist()))
check("head_tip.xy 取 neck 的 xy", abs(sa["head_tip"][0]) < 1e-9 and abs(sa["head_tip"][1]) < 1e-9)
# left_shoulder stageA=(0.05,0.06,0.76) -> rz180 -> (-0.05,-0.06,0.76)
check("joints 值 = rz180(stageA)（x/y 反号）",
      np.allclose(joints["left_shoulder"], [-0.05, -0.06, 0.76]), str(joints["left_shoulder"]))
check("rz180 z 不变", abs(core.rz180((1, 2, 3))[2] - 3.0) < 1e-9)
check("finalize 后 17 关节齐 + 无缺", core.check_complete(joints) == [], str(core.check_complete(joints)))

# 键名沿用 canonical 侧（不额外换名）：left_* 仍在 left_*
check("left/right 键不被交换", "left_shoulder" in joints and "right_shoulder" in joints)

print("[test_joints_from_skeleton] %d ok, %d bad" % (OK, len(BAD)))
for n, d in BAD:
    print("  FAIL", n, d)
sys.exit(1 if BAD else 0)
