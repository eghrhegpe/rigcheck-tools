# -*- coding: utf-8 -*-
"""test_joints_from_skeleton.py — joints_from_skeleton 纯逻辑单测（系统 python 直接跑，不需要 bpy）

钉住三件容易错、错了很贵的事：
  1. 骨名 → canonical 关节的对应（子骨 head；head_tip=Head.tail）；
  2. Kabsch 能精确复原已知刚体变换；
  3. finalize：head_tip 用网格顶 z2；joints 值做 rz180（x/y 反号、z 不变）。
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import numpy as np  # noqa: E402
from joints import joints_from_skeleton_core as core  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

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

# ── 3b. 莲系谱逃生舱：yaw 旋转 / 趾向自证 / 显式换侧（默认绝不自动，docs/2026-12-08-joints_from_skeleton §四）──
q = core.yaw_about((1.0, 0.0, 0.5), 90, (0.0, 0.0, 0.0))
check("yaw_about 90°（Rz 约定，逆时针）", np.allclose(q, (0.0, 1.0, 0.5), atol=1e-12), str(q.tolist()))
q = core.yaw_about((1.0, 0.0, 0.5), 180, (0.5, 0.5, 0.0))
check("yaw_about 绕 pivot 而非原点", np.allclose(q, (0.0, 1.0, 0.5), atol=1e-12), str(q.tolist()))
sw = core.yaw_set({"a": (1.0, 0.0, 2.0)}, 270, (0, 0, 0))["a"]
check("yaw_set 整套转且 z 不动", np.allclose(sw, (0.0, -1.0, 2.0), atol=1e-12), str(sw.tolist()))
fd = core.forward_dir((0.0, -1.0, 0.0), (0.0, 0.0, 0.0))
check("forward_dir 归一化", np.allclose(fd, (0.0, -1.0, 0.0)))
check("forward_dir 退化给 None", core.forward_dir((1, 1, 0), (1, 1, 9)) is None)
bb2 = dict(bones)
bb2["L_ToeBase"] = bone("L_ToeBase", (0.05, -0.05, 0.0), (0.05, -0.12, 0.0))
bb2["R_ToeBase"] = bone("R_ToeBase", (-0.05, -0.05, 0.0), (-0.05, -0.12, 0.0))
check("build_raw 抓到 left_toe", np.allclose(core.build_raw(bb2)["left_toe"], (0.05, -0.05, 0.0)))
check("finalize 默认不换侧（41 骨纪律）", "left_shoulder" in joints)   # 上方 joints 用默认 swap
jj, _ = core.finalize(stageA, z2=1.0, swap=True)
check("finalize swap=True 才换侧", np.allclose(jj["right_shoulder"], joints["left_shoulder"]))
check("swap 后仍是 17 键", len(jj) == 17 and core.check_complete(jj) == [])
check("side_swap_needed：left 落 +X 判 True",
      core.side_swap_needed({"left_shoulder": (0.1, 0, 0.7), "left_elbow": (0.2, 0, 0.5),
                             "left_wrist": (0.3, 0, 0.4)}))
check("side_swap_needed：left 落 −X 判 False（41 骨常态）",
      not core.side_swap_needed({"left_shoulder": (-0.1, 0, 0.7), "left_elbow": (-0.2, 0, 0.5),
                                 "left_wrist": (-0.3, 0, 0.4)}))

# ── 4. to_stageA：套刚体变换的约定（post ≈ pre @ R.T + t，与 kabsch 同一方向）──
R4 = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])  # Rz(90)
t4 = np.array([1.0, 2.0, 3.0])
sa4 = core.to_stageA({"pelvis": np.array([1.0, 0.0, 0.5])}, R4, t4)
check("to_stageA 用 R@v+t（转置写错即红）",
      np.allclose(sa4["pelvis"], R4 @ np.array([1.0, 0.0, 0.5]) + t4),
      str(sa4["pelvis"].tolist()))

# kabsch ↔ to_stageA 闭环：同一 R0/t0 生成 post，再拟合回去套点，落点必须等于直接变换
ax = np.radians(25.0)
R0z = np.array([[np.cos(ax), -np.sin(ax), 0], [np.sin(ax), np.cos(ax), 0], [0, 0, 1]])
ay = np.radians(40.0)
R0y = np.array([[np.cos(ay), 0, np.sin(ay)], [0, 1, 0], [-np.sin(ay), 0, np.cos(ay)]])
R0 = R0z @ R0y
Q0 = P @ R0.T + ttrue
Rf, tf = core.kabsch(P, Q0)
for v in ([0.1, 0.2, 0.7], [-0.3, 0.0, 0.0]):
    va = np.asarray(v)
    check("kabsch→to_stageA 闭环 v=%s" % v,
          np.allclose(core.to_stageA({"j": va}, Rf, tf)["j"], va @ R0.T + ttrue, atol=1e-9))

# ── 5. check_complete 有判别力：缺哪个报哪个 ──────────────────────────
check("REQUIRED 恰 17 键", len(core.REQUIRED) == 17, str(len(core.REQUIRED)))
broken = dict(joints)
del broken["left_ankle"]
check("缺 left_ankle 精确报出", core.check_complete(broken) == ["left_ankle"],
      str(core.check_complete(broken)))
check("齐全时返回空", core.check_complete(joints) == [])

# ── 6. 别名回退：每族至少钉一条 + Spine02 走 tail 的特殊分支 ──────────
def _swap(bd, old, new):
    out = dict(bd)
    out[new] = out.pop(old)
    return out

for old, new, key in (("L_Forearm", "L_Lowerarm", "left_elbow"),
                      ("L_Forearm", "L_Elbow", "left_elbow"),
                      ("L_Thigh", "L_Upperleg", "left_thigh"),
                      ("L_Calf", "L_Shin", "left_knee"),
                      ("L_Foot", "L_Ankle", "left_ankle")):
    ba = _swap(bones, old, new)
    got = core.build_raw(ba)
    check("别名 %s→%s" % (old, new), np.allclose(got[key], ba[new]["head"]), str(got[key]))

# R_Hand→R_Wrist 那条其实测的是右腕，补回正确断言
ba = _swap(bones, "R_Hand", "R_Wrist")
check("别名 R_Hand→R_Wrist 落 right_wrist",
      np.allclose(core.build_raw(ba)["right_wrist"], ba["R_Wrist"]["head"]))

# 无 Neck 系列时退到 Spine02，取 tail（唯一走 tail 的候选分支）
bs = {k: v for k, v in bones.items() if k != "NeckTwist01"}
bs["Spine02"] = bone("Spine02", (0, 0, 0.70), (0, 0, 0.75))
check("neck 回退 Spine02.tail", np.allclose(core.build_raw(bs)["neck"], (0, 0, 0.75)))

# Pelvis 缺失时回退 Hip
bh = {("Hip" if k == "Pelvis" else k): v for k, v in bones.items()}
check("pelvis 回退 Hip", np.allclose(core.build_raw(bh)["pelvis"], (0, 0, 0.50)))

# Tripo 真骨架同时有 Hip 与 Pelvis——候选顺序即优先级，Pelvis 必须压过 Hip
bb = dict(bones)
bb["Hip"] = bone("Hip", (0, 0, 0.52), (0, 0, 0.53))
check("Pelvis 与 Hip 并存时优先 Pelvis",
      np.allclose(core.build_raw(bb)["pelvis"], (0, 0, 0.50)))

print("[test_joints_from_skeleton] %d ok, %d bad" % (OK, len(BAD)))
for n, d in BAD:
    print("  FAIL", n, d)
# 计数下限钉住「至少跑了这么多项」——删 check 行不会静默变绿
_MIN = 44
if OK + len(BAD) < _MIN:
    print("  FAIL 断言总数 %d < %d（有测试没跑到）" % (OK + len(BAD), _MIN))
    BAD.append(("count-floor", ""))
raise SystemExit(emit_rc(1 if BAD else 0))
