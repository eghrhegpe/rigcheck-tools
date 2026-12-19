# -*- coding: utf-8 -*-
"""joints_from_skeleton_core.py — `joints_from_skeleton` 的纯逻辑（无 bpy，单测钉住）

为什么单独拆：`joints_from_skeleton.py` 顶层依赖 bpy（Blender 脚本），系统 python 导不进去，
骨名映射 / Kabsch 刚体拟合 / 坐标收尾就没法用测试钉死。这里只放与 bpy 无关的纯函数。

约定（与 smart_metarig 对齐，docs/2026-12-08-joints_from_skeleton）：
  - 骨名 → canonical 关节：关节取「子骨 head」（如 elbow=L_Forearm.head、ankle=L_Foot.head），
    head_tip 先取 Head.tail（Tripo 的 Head 骨很短，实际由 finalize 用网格顶 z2 覆盖）。
  - Tripo 的 `L_*` 在 stageA 帧落 −X，恰是 GT 的 .R；故 json 键名沿用 canonical(Tripo) 侧、
    **不做额外换名**，交给 smart_metarig 内部那次 swap 落到正确骨。
    例外是 42 骨 GLB 系谱（莲）：朝向差 180°、L_* 落 +X——用 --yaw 180 --swap yes 两个
    显式逃生舱处理，**不自动判**（对称网格上 x 符号与几何分都会骗人，docs/2026-12-08-joints_from_skeleton §四）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np


def pick(bones, *cands):
    """返回 bones 里第一个存在的候选骨名。"""
    for c in cands:
        if c in bones:
            return c
    raise KeyError("none of %r in bones (%d): %s" % (cands, len(bones), sorted(bones)))


def _v(bones, name, end):
    return np.asarray(bones[name][end], dtype=float)


def build_raw(bones):
    """{骨名: {'head':(x,y,z),'tail':(x,y,z)}} → {canonical 关节: np.array}（骨架 raw 帧）。

    17 个必需关节之外，有趾骨时另存 left/right_toe（仅供朝向自证，不进 joints.json）。
    """
    pelvis = _v(bones, pick(bones, "Pelvis", "Hip"), "head")
    neck_name = pick(bones, "NeckTwist01", "Neck", "Spine02")
    neck = _v(bones, neck_name, "tail" if neck_name == "Spine02" else "head")
    head_tip = _v(bones, pick(bones, "Head"), "tail")
    J = {"pelvis": pelvis, "neck": neck, "head_tip": head_tip}
    for side, pre in (("left", "L_"), ("right", "R_")):
        up = pick(bones, pre + "Upperarm", pre + "Arm", pre + "Shoulder")
        fore = pick(bones, pre + "Forearm", pre + "Lowerarm", pre + "Elbow")
        hand = pick(bones, pre + "Hand", pre + "Wrist")
        thigh = pick(bones, pre + "Thigh", pre + "Upperleg")
        calf = pick(bones, pre + "Calf", pre + "Lowerleg", pre + "Shin")
        foot = pick(bones, pre + "Foot", pre + "Ankle")
        J[side + "_shoulder"] = _v(bones, up, "head")
        J[side + "_elbow"] = _v(bones, fore, "head")
        J[side + "_wrist"] = _v(bones, hand, "head")
        J[side + "_hand_tip"] = _v(bones, hand, "tail")
        J[side + "_thigh"] = _v(bones, thigh, "head")
        J[side + "_knee"] = _v(bones, calf, "head")
        J[side + "_ankle"] = _v(bones, foot, "head")
        toe = next((pre + n for n in ("ToeBase", "Toe", "Ball") if pre + n in bones), None)
        if toe:
            J[side + "_toe"] = _v(bones, toe, "head")   # 仅朝向自证用，finalize 前剔除
    return J


def kabsch(pre, post):
    """找 R(3×3), t 使 post ≈ pre @ R.T + t（最小二乘、无缩放）。SVD 解法。"""
    pre = np.asarray(pre, dtype=float)
    post = np.asarray(post, dtype=float)
    cp = pre.mean(0)
    cq = post.mean(0)
    H = (pre - cp).T @ (post - cq)
    U, S, Vt = np.linalg.svd(H)
    d = float(np.sign(np.linalg.det(Vt.T @ U.T)))
    R = Vt.T @ np.diag([1.0, 1.0, d]) @ U.T
    t = cq - R @ cp
    return R, t


def to_stageA(raw, R, t):
    """raw 帧 → stageA 帧（套 OBJ 实测的刚体变换 R,t）。"""
    return {k: (R @ np.asarray(v, dtype=float) + t) for k, v in raw.items()}


def rz180(v):
    """绕 Z 转 180°：x,y 反号、z 不变（smart_metarig 会对 joints 值做 ROT_BACK=Rz(-180)）。"""
    v = np.asarray(v, dtype=float)
    return np.array([-v[0], -v[1], v[2]])


def yaw_about(v, deg, pivot):
    """绕过 pivot 的竖直轴转 deg（逆时针为正，同 Rz(+deg) 作用在 x,y）。"""
    th = np.radians(float(deg))
    c, s = np.cos(th), np.sin(th)
    v = np.asarray(v, dtype=float)
    d = v - np.asarray(pivot, dtype=float)
    return np.array([pivot[0] + d[0] * c - d[1] * s,
                     pivot[1] + d[0] * s + d[1] * c,
                     v[2]])


def yaw_set(joints, deg, pivot):
    """整套关节绕 pivot 转 deg。"""
    return {k: yaw_about(v, deg, pivot) for k, v in joints.items()}


def forward_dir(toe, foot):
    """趾−踝 的水平单位向量（骨架自己声明的「前」）；无趾骨/退化返回 None。"""
    d = np.asarray(toe, dtype=float) - np.asarray(foot, dtype=float)
    d[2] = 0.0
    n = float(np.linalg.norm(d))
    return d / n if n > 1e-6 else None


def side_swap_needed(stageA):
    """侧别规则（docs/2026-12-08-joints_from_skeleton 坑3 的推广）：json 的 left_* 必须装**落 −X** 的那侧关节
    （−X = GT 的 .R；smart_metarig 内部那次 key swap 靠这个约定落对骨）。
    41 骨 Tripo FBX 的 L_* 天然落 −X（不触发）；42 骨 GLB 系谱的 L_* 落 +X（触发换名）。
    取肩/肘/腕三点 x 中位判，抗单点噪声。"""
    xs = [float(np.asarray(stageA[k], dtype=float)[0])
          for k in ("left_shoulder", "left_elbow", "left_wrist") if k in stageA]
    return bool(xs) and float(np.median(xs)) > 0.0


def swap_side_keys(joints):
    """把 left_*/right_* 键名互换、值不动（配合 side_swap_needed 用）。其余键原样。"""
    out = {}
    for k, v in joints.items():
        if k.startswith("left_"):
            out["right_" + k[5:]] = v
        elif k.startswith("right_"):
            out["left_" + k[6:]] = v
        else:
            out[k] = v
    return out


def finalize(stageA, z2, swap=False):
    """stageA 关节 → (joints.json 用的 joints 字典, 修正后的 stageA)。

    head_tip 覆盖为「颈 xy + 网格顶 z2」——Tripo 的 Head.tail 太短，不是头顶（docs/2026-12-08-joints_from_skeleton）。
    值做 rz180 以抵消 smart_metarig 的 ROT_BACK。**侧别默认不换**（41 骨 FBX 的 L_* 天然落 −X，
    docs/2026-12-08-joints_from_skeleton 坑3）；仅当骨架系谱相反（如 42 骨 GLB）时由调用方显式 swap=True——
    自动判 x 符号在不对称姿态下会误伤，故不做（见 side_swap_needed 注释）。
    """
    stageA = {k: np.asarray(v, dtype=float) for k, v in stageA.items()}
    neck = stageA["neck"]
    stageA["head_tip"] = np.array([neck[0], neck[1], float(z2)])
    out = {}
    for k, v in stageA.items():
        out[k] = [round(float(c), 5) for c in rz180(v)]
    if swap:
        out = swap_side_keys(out)
    return dict(sorted(out.items())), stageA


REQUIRED = (
    "pelvis", "neck", "head_tip",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_hand_tip", "right_hand_tip",
    "left_thigh", "right_thigh", "left_knee", "right_knee", "left_ankle", "right_ankle",
)


def check_complete(joints):
    """返回缺失的必需关节名列表（空=齐全）。"""
    return [k for k in REQUIRED if k not in joints]
