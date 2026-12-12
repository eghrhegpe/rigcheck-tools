# -*- coding: utf-8 -*-
"""anim_walkgen.py — 用数值 IK 重生成 walk：脚落在轨迹上，不再滑 97mm

    blender -b asset.blend --python anim_walkgen.py -- [--write out.blend] [--stride 240] [--lift 55]

为什么（docs/766）：修好 IK_FK 的 walk 在角度上完全合规（膝 0..25°、髋 -34..32°），
但两处「一眼假」：

  - **脚掌俯冲**：脚踝无 FK 键，脚掌俯仰 -77.6°..-13.2°（芭蕾脚）；
  - **支撑相滑移 97mm**：纯 FK 摆腿，脚走弧线，踩地那 40% 的时间里横向挪了 9.7cm。

补脚踝键只能治第一条（都拉到 rest ±20° 内）。第二条必须让脚**按轨迹走**：
给每只脚一条世界轨迹（支撑相匀速后移、摆动相抬 55mm 前移），再用数值 IK
反解 `thigh_fk/shin_fk` 两个 X 角，最后用 `foot_fk` 把脚掌压回 rest。
髋部同时加 8mm 上下、6mm 左右摆动——因为脚在解里，身体起伏不会把脚带走。

纪律：
  - 只在**副本**上写（`--write` 必填才落盘），原 action 改名保留；
  - 解不出来（腿够不到）时退回该帧上一姿态，不让脚飞出腿长；
  - 全程 `IK_FK=1`，网格 hide_viewport 提速，解完恢复。
"""
import argparse
import json
import math
import os
import sys
from pathlib import Path

try:
    import bpy           # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riglib import bind_action, clear_pose, fk_mode, mesh_children, pick_armature  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

REV = 1


def _args(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", default=None, help="另存路径（必填才落盘）")
    ap.add_argument("--out", default=None, help="读数 JSON")
    ap.add_argument("--frames", type=int, default=60)
    ap.add_argument("--stride", type=float, default=240.0, help="步幅 mm（两脚前后位移）")
    ap.add_argument("--lift", type=float, default=55.0, help="抬脚高度 mm")
    ap.add_argument("--stance", type=float, default=0.6, help="支撑相占比")
    ap.add_argument("--bob", type=float, default=8.0, help="髋上下 mm")
    ap.add_argument("--sway", type=float, default=6.0, help="髋左右 mm")
    ap.add_argument("--iters", type=int, default=18, help="每帧 IK 迭代次数")
    ap.add_argument("--arms-down", default="auto", choices=["auto", "off"],
                    help="T/A-pose 绑定的件把手放下来（莲 rest 手高=肩高，不放手就是僵尸直伸）")
    ap.add_argument("--arm-swing", type=float, default=18.0, help="上臂前后摆（度）")
    ap.add_argument("--lean", type=float, default=3.0,
                    help="上身前倾（度，正值=前倾；作用在 spine_fk.X，负 X 才是前倾）")
    ap.add_argument("--chest-twist", type=float, default=5.0, help="胸椎反向扭转（度，绕 spine_fk.Y）")
    ap.add_argument("--elbow", type=float, default=25.0,
                    help="肘的**绝对**目标角（度，0=直臂）。各件 bind 肘 35–63° 不等，"
                         "给增量会把这件掰直、把那件掰反（实测芦花 -33°过伸）")
    ap.add_argument("--elbow-swing", type=float, default=6.0, help="肘随摆动的额外屈曲（度）")
    ap.add_argument("--smooth", type=int, default=0,
                    help="关键帧圆周平滑半径（帧）；默认 0——平滑关节角会抖出 18mm 脚位误差")
    ap.add_argument("--drop-stills", action="store_true",
                    help="把整段幅度 <5mm 的「动作」改名 still_*（定格姿势不该占动作名）")
    return ap.parse_args(argv)


def foot_target(p, base_yz, stride, lift, stance):
    """p∈[0,1) 相位 → 脚 head 的世界目标（支撑相后移、摆动相抬脚前移）。

    base_yz 必须是**两脚共用**的中线与地面，不能各用各的 rest：四件实测 rest
    左脚比右脚靠后 78–103mm、高 29–75mm（放松站姿），照着 rest 生成就是天生跛脚。
    """
    y0, z0 = base_yz
    if p < stance:
        u = p / stance
        y = y0 + stride / 2.0 - stride * u
        z = z0
    else:
        u = (p - stance) / (1.0 - stance)
        y = y0 - stride / 2.0 + stride * u
        z = z0 + lift * math.sin(math.pi * u)
    return y, z


def solve(arm, side, ty, tz, iters, init=None, ksign=1.0):
    """数值 IK（Gauss-Newton）：解 thigh_fk 的 X/Z 与 shin_fk 的 X，使脚 head 贴 (y,z)。

    为什么不用单轴扫：各件大腿骨的局部 X 不一定是屈伸轴（实测右腿解不动，
    支撑相偏 117mm）。这里用 3 个自由度的数值雅可比，2 个残差最小二乘，
    解不动就退上一帧，绝不把脚甩出腿长。
    """
    th = arm.pose.bones.get(f"thigh_fk.{side}")
    sh = arm.pose.bones.get(f"shin_fk.{side}")
    foot = arm.pose.bones.get(f"DEF-foot.{side}") or arm.pose.bones.get(f"foot.{side}")
    if not (th and sh and foot):
        return None
    for pb in (th, sh):
        pb.rotation_mode = "XYZ"

    cur = list(init) if init else [float(th.rotation_euler[0]), float(th.rotation_euler[2]),
                                   float(sh.rotation_euler[0])]

    def apply(v):
        th.rotation_euler = (v[0], float(th.rotation_euler[1]), v[1])
        sh.rotation_euler = (v[2], float(sh.rotation_euler[1]), float(sh.rotation_euler[2]))
        bpy.context.view_layer.update()
        h = np.array(arm.matrix_world @ foot.head) * 1000.0
        return np.array([h[1] - ty, h[2] - tz]), h

    r, _ = apply(cur)
    cost = float(r @ r)
    cur, r = _gn(cur, apply, r, cost, iters, ksign)
    cost = float(r @ r)
    apply(cur)
    if cost <= 4.0:          # 残差 ≤2mm，够用
        return cur
    # 直腿位是雅可比奇点：残差对一阶小转动不敏感，GN 会原地返回 [0,0,0]
    #（实测右腿 err 148mm、解全是 0）。给一个屈膝种子再解，取残差小的那个。
    best, best_cost = cur, cost
    for seed in ([-0.45, 0.0, 0.55], [-0.75, 0.0, 0.95]):
        cur2 = _clamp(list(seed), ksign)
        r2, _ = apply(cur2)
        c2 = float(r2 @ r2)
        cur2, r2 = _gn(cur2, apply, r2, c2, iters, ksign)
        c2 = float(r2 @ r2)
        if c2 < best_cost:
            best, best_cost = cur2, c2
    apply(best)
    return best


def _gn(cur, apply, r, cost, iters, ksign):
    """带步长线搜索的 Gauss-Newton 主体（solve 首次与多初值共用）。"""
    eps = math.radians(1.0)
    for _ in range(iters):
        J = np.zeros((2, 3))
        for k in range(3):
            probe = list(cur)
            probe[k] += eps
            rp, _ = apply(probe)
            J[:, k] = (rp - r) / eps
        apply(cur)
        try:
            dp, *_ = np.linalg.lstsq(J, -r, rcond=None)
        except np.linalg.LinAlgError:
            break
        lim = math.radians(12.0)
        dp = np.clip(dp, -lim, lim)
        improved = False
        for scale in (1.0, 0.5, 0.25):
            trial = _clamp([cur[k] + scale * float(dp[k]) for k in range(3)], ksign)
            rt, _ = apply(trial)
            ct = float(rt @ rt)
            if ct < cost - 1e-6:
                cur, r, cost, improved = trial, rt, ct, True
                break
        if not improved:
            break
    return cur, r


def _reach(ty, tz, hy, hz, leg, cap=0.96):
    """目标超出腿长 96% 时沿 hip→target 方向拉回来。

    实测不改的后果：芳乃/芦花两脚触地高度差 9~11mm——不是权重问题，是 IK 在
    接近伸直时够不到目标，解停在那儿。夹取比加迭代便宜且不会抖。
    """
    dy, dz = ty - hy, tz - hz
    d = math.hypot(dy, dz)
    lim = leg * cap
    if d <= lim or d < 1e-6:
        return ty, tz
    k = lim / d
    return hy + dy * k, hz + dz * k


def press_foot(arm, side, target_pitch):
    """转 foot_fk 把脚掌压回 rest 俯仰（5° 增益量一次）。

    必须在解腿**之前**做：转 foot_fk 会带着 DEF-foot 的 head 一起走，若在 IK
    之后再压，脚会离开目标点（实测支撑相 y 抖出几十毫米，CV 算成 632%）。
    """
    fk = arm.pose.bones.get(f"foot_fk.{side}")
    if fk is None:
        return
    fk.rotation_mode = "XYZ"
    zero = tuple(fk.rotation_euler)
    pb = arm.pose.bones[f"DEF-foot.{side}"]

    def pitch():
        v = np.array((arm.matrix_world @ pb.tail) - (arm.matrix_world @ pb.head))
        return float(np.degrees(np.arctan2(v[2], np.linalg.norm(v[:2]))))

    fk.rotation_euler = (zero[0] + math.radians(5.0), zero[1], zero[2])
    bpy.context.view_layer.update()
    p1 = pitch()
    fk.rotation_euler = zero
    bpy.context.view_layer.update()
    p0 = pitch()
    gain = (p1 - p0) / 5.0
    if abs(gain) > 0.2:
        fk.rotation_euler = (zero[0] + math.radians((target_pitch - p0) / gain), zero[1], zero[2])
        bpy.context.view_layer.update()


def _fcurves(act):
    legacy = getattr(act, "fcurves", None)
    if legacy is not None:
        yield from legacy
        return
    for layer in getattr(act, "layers", []) or []:
        for strip in getattr(layer, "strips", []) or []:
            for bag in getattr(strip, "channelbags", []) or []:
                yield from bag.fcurves


def _clamp(v, ksign):
    """膝只能往屈曲方向折（反向就是反关节，实测初版解出 -36°），大腿外摆限 ±15°。"""
    out = list(v)
    out[0] = max(-math.radians(120.0), min(math.radians(120.0), out[0]))
    out[1] = max(-math.radians(15.0), min(math.radians(15.0), out[1]))
    knee = ksign * out[2]
    out[2] = ksign * max(0.0, min(math.radians(150.0), knee))
    return out


def knee_sign(arm, side):
    """转 shin_fk.X +8°，膝屈曲是正还是负（各件轴不一致，别硬编码）。"""
    sh = arm.pose.bones.get(f"shin_fk.{side}")
    th = arm.pose.bones.get(f"thigh_fk.{side}")
    foot = arm.pose.bones.get(f"DEF-foot.{side}")
    if not (sh and th):
        return 1.0
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    def knee():
        a = np.array((arm.matrix_world @ th.tail) - (arm.matrix_world @ th.head))
        b = np.array((arm.matrix_world @ sh.tail) - (arm.matrix_world @ sh.head))
        c = np.dot(a, b) / max(1e-9, np.linalg.norm(a) * np.linalg.norm(b))
        return float(np.degrees(np.arccos(np.clip(c, -1, 1))))
    k0 = knee()
    sh.rotation_mode = "XYZ"
    old = tuple(sh.rotation_euler)
    sh.rotation_euler = (old[0] + math.radians(8.0), old[1], old[2])
    bpy.context.view_layer.update()
    k1 = knee()
    sh.rotation_euler = old
    bpy.context.view_layer.update()
    return 1.0 if k1 >= k0 else -1.0


def elbow_sign(arm, side):
    """转 forearm_fk.X +8°，肘角变大（更屈）还是变小——各件轴不一致，别硬编码。

    实测丛雨 rest 肘已是 63°（不是直的），所以只能加 5–12°，不能拉直。
    """
    ua = arm.pose.bones.get(f"upper_arm_fk.{side}")
    fa = arm.pose.bones.get(f"forearm_fk.{side}")
    if not (ua and fa):
        return 0.0
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()

    def ang():
        a = np.array((arm.matrix_world @ ua.tail) - (arm.matrix_world @ ua.head))
        b = np.array((arm.matrix_world @ fa.tail) - (arm.matrix_world @ fa.head))
        c = np.dot(a, b) / max(1e-9, np.linalg.norm(a) * np.linalg.norm(b))
        return float(np.degrees(np.arccos(np.clip(c, -1, 1))))

    a0 = ang()
    fa.rotation_mode = "XYZ"
    old = tuple(fa.rotation_euler)
    fa.rotation_euler = (old[0] + math.radians(8.0), old[1], old[2])
    bpy.context.view_layer.update()
    a1 = ang()
    fa.rotation_euler = old
    bpy.context.view_layer.update()
    return 1.0 if a1 >= a0 else -1.0


def arm_down(arm, side, target_z_mm, limit=100.0):
    """把「T/A-pose 绑定的手」放下来：绕最能降手的轴转，二分到目标手高。

    四件实测 rest 手高：丛雨 528 / 芳乃 432 / 芦花 497（都在髋下，自然下垂），
    莲 **762**（肩 758，手在肩高——这是 T-pose 绑定）。同一套参数套上去，
    莲就成了「僵尸直伸手」。
    """
    ua = arm.pose.bones.get(f"upper_arm_fk.{side}")
    hand = arm.pose.bones.get(f"DEF-hand.{side}")
    if ua is None or hand is None:
        return None

    def hz():
        return float((arm.matrix_world @ hand.head).z * 1000.0)

    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    z0 = hz()
    if z0 <= target_z_mm + 20.0:
        return None                      # 已经垂下来了，不用动
    best = None
    for idx in range(3):
        ua.rotation_mode = "XYZ"
        r = [0.0, 0.0, 0.0]
        r[idx] = math.radians(15.0)
        ua.rotation_euler = r
        bpy.context.view_layer.update()
        dz = hz() - z0
        ua.rotation_euler = (0.0, 0.0, 0.0)
        bpy.context.view_layer.update()
        if best is None or abs(dz) > abs(best[2]):
            best = (idx, 1.0 if dz < 0 else -1.0, dz)
    idx, sgn, _ = best
    lo, hi = 0.0, limit
    for _ in range(12):
        mid = (lo + hi) / 2.0
        r = [0.0, 0.0, 0.0]
        r[idx] = sgn * math.radians(mid)
        ua.rotation_euler = r
        bpy.context.view_layer.update()
        if hz() > target_z_mm:
            lo = mid
        else:
            hi = mid
    ua.rotation_euler = (0.0, 0.0, 0.0)
    bpy.context.view_layer.update()
    return (idx, sgn, (lo + hi) / 2.0)


def probe_axis(arm, side, bone, kind):
    """逐轴 +8° 看效果，挑出「这件的这根骨」真正的轴。

    kind="swing"：要求 DEF-hand 的 y 位移最大（前后摆），符号取 +y。
    kind="bend" ：要求肘角变化最大（屈伸），符号取「角度变大」。

    为什么不能硬编码 X：莲的 rest 肘只有 1.7°、丛雨 63°，同样 +X 8° 一件是
    抬手一件是屈肘（实测莲被摆成「僵尸手」直伸向前）。
    """
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return 0, 1.0
    pb.rotation_mode = "XYZ"
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    hand = arm.pose.bones.get(f"DEF-hand.{side}")
    ua = arm.pose.bones.get(f"DEF-upper_arm.{side}")
    fa = arm.pose.bones.get(f"DEF-forearm.{side}")

    def hand_y():
        return float((arm.matrix_world @ hand.head)[1]) if hand else 0.0

    def ang():
        a = np.array((arm.matrix_world @ ua.tail) - (arm.matrix_world @ ua.head))
        b = np.array((arm.matrix_world @ fa.tail) - (arm.matrix_world @ fa.head))
        c = np.dot(a, b) / max(1e-9, np.linalg.norm(a) * np.linalg.norm(b))
        return float(np.degrees(np.arccos(np.clip(c, -1, 1))))

    y0, a0 = hand_y(), ang()
    best = (0, 1.0, -1e9)
    for idx in range(3):
        r = [0.0, 0.0, 0.0]
        r[idx] = math.radians(8.0)
        pb.rotation_euler = r
        bpy.context.view_layer.update()
        score = (hand_y() - y0) * 1000.0 if kind == "swing" else (ang() - a0)
        pb.rotation_euler = (0.0, 0.0, 0.0)
        bpy.context.view_layer.update()
        if abs(score) > abs(best[2]):
            best = (idx, 1.0 if score >= 0 else -1.0, score)
        y0_now = hand_y()
        y0 = y0_now if kind == "swing" else y0
    return best[0], best[1]


def rest_elbow(arm, side):
    """rest 时的肘角（度）——各件 35–63° 不等，`--elbow` 按绝对角给，转成增量。"""
    ua = arm.pose.bones.get(f"DEF-upper_arm.{side}")
    fa = arm.pose.bones.get(f"DEF-forearm.{side}")
    if not (ua and fa):
        return 0.0
    a = np.array((arm.matrix_world @ ua.tail) - (arm.matrix_world @ ua.head))
    b = np.array((arm.matrix_world @ fa.tail) - (arm.matrix_world @ fa.head))
    c = np.dot(a, b) / max(1e-9, np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.degrees(np.arccos(np.clip(c, -1, 1))))


def _amp(arm, act):
    """整段幅度：手/脚/头标记点相对均值的最大偏离（mm），与 anim_limits 同口径。"""
    marks = [pb for pb in (arm.pose.bones.get(n) for n in
                           ("DEF-hand.L", "DEF-hand.R", "DEF-foot.L", "DEF-foot.R",
                            "DEF-head", "head")) if pb is not None]
    if not marks:
        return 0.0
    bind_action(arm, act)
    f0, f1 = (int(round(x)) for x in act.frame_range)
    pos = []
    for f in range(f0, f1 + 1):
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        pos.append([np.array(arm.matrix_world @ pb.head) for pb in marks])
    p = np.array(pos)
    return float(np.linalg.norm(p - p.mean(axis=0), axis=2).max() * 1000)


def main(argv=None):
    if argv is None:
        argv = sys.argv
        argv = argv[argv.index("--") + 1:] if "--" in argv else []
    a = _args(argv)
    if bpy is None:
        print("NO_BPY")
        return 2
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE")
        return 2
    ad = arm.animation_data or arm.animation_data_create()
    nla = [(t, t.mute) for t in (ad.nla_tracks or [])]
    for t, _ in nla:
        t.mute = True
    fk_mode(arm)                          # IK_FK 全切 FK + 两次求值（性质驱动要两遍）

    meshes = mesh_children(arm)
    for ob in meshes:
        ob.hide_viewport = True

    ad.action = None
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    rest = {}
    for s in "LR":
        h = np.array(arm.matrix_world @ arm.pose.bones[f"DEF-foot.{s}"].head) * 1000.0
        rest[s] = h
    rest_pitch = {}
    for s in "LR":
        pb = arm.pose.bones[f"DEF-foot.{s}"]
        v = np.array((arm.matrix_world @ pb.tail) - (arm.matrix_world @ pb.head))
        rest_pitch[s] = float(np.degrees(np.arctan2(v[2], np.linalg.norm(v[:2]))))

    # 腿长按「髋→脚」实测距离取，不能把 DEF-thigh/DEF-shin 的骨长相加：
    # Rigify 的 DEF 骨是半长骨（芳乃 149+108=258mm），口碑距离其实是 502mm，
    # 用错会让可达性夹取把脚拉到髋下 118mm（实测脚 z 飙到 337mm）。
    leg_len = {}
    for s in "LR":
        hip0 = np.array(arm.matrix_world @ arm.pose.bones[f"thigh_fk.{s}"].head) * 1000.0
        foot0 = np.array(arm.matrix_world @ arm.pose.bones[f"DEF-foot.{s}"].head) * 1000.0
        leg_len[s] = float(np.linalg.norm(foot0 - hip0))
    # 共同中线/地面（左右 rest 不对称，见 foot_target 注释）
    base_y = float((rest["L"][1] + rest["R"][1]) / 2.0)
    base_z = float(min(rest["L"][2], rest["R"][2]))
    base = (base_y, base_z)
    stance_mask = {"L": [], "R": []}
    track = {"L": [], "R": []}

    ksign = {}
    for s in "LR":
        clear_pose(arm, keep_mode=True)
        bpy.context.view_layer.update()
        ksign[s] = knee_sign(arm, s)
    print("KNEE_SIGN", {k: int(v) for k, v in ksign.items()})
    esign, elbow0, ax_u, ax_e = {}, {}, {}, {}
    for s in "LR":
        clear_pose(arm, keep_mode=True)
        bpy.context.view_layer.update()
        elbow0[s] = rest_elbow(arm, s)
        ax_u[s] = probe_axis(arm, s, f"upper_arm_fk.{s}", "swing")
        ax_e[s] = probe_axis(arm, s, f"forearm_fk.{s}", "bend")
        esign[s] = ax_e[s][1]
    print("REST_ELBOW", {k: round(v, 1) for k, v in elbow0.items()})
    downs = {}
    if a.arms_down == "auto":
        hz_hip = float((arm.matrix_world @ arm.pose.bones["hips"].head).z * 1000.0)
        for s_ in "LR":
            clear_pose(arm, keep_mode=True)
            bpy.context.view_layer.update()
            downs[s_] = arm_down(arm, s_, hz_hip - 120.0)
        print("ARMS_DOWN", {k: (v[0], int(v[1]), round(v[2], 1)) if v else None
                            for k, v in downs.items()})
    print("ARM_AXIS", {k: (ax_u[k][0], int(ax_u[k][1]), ax_e[k][0], int(ax_e[k][1])) for k in "LR"})
    print("ELBOW_SIGN", {k: int(v) for k, v in esign.items()})

    act = bpy.data.actions.new("walk_cycle_v2")
    act.use_fake_user = True
    ad.action = None          # 解算期间不挂 action，详见文件头「两段式打键」
    rec = {}

    hips = arm.pose.bones.get("hips") or arm.pose.bones.get("DEF-hips")
    prev = {}
    hips_R = None
    if hips is not None:
        hips_R = np.array(hips.bone.matrix_local.to_3x3().inverted())

    # 髋高与「这一步够不够得着」有关：rest 时腿已是伸直（髋→脚 = 腿长），
    # 目标横向一偏就必须屈膝，否则 IK 停在伸直位（实测左右脚触地差 10mm）。
    # 逐帧算「两腿都需要多低」，取最大值压髋，这是真走路的屈膝量。
    hip_y = {s: float((arm.matrix_world @ arm.pose.bones[f"thigh_fk.{s}"].head)[1] * 1000.0)
             for s in "LR"}
    hip_z0 = {s: float((arm.matrix_world @ arm.pose.bones[f"thigh_fk.{s}"].head)[2] * 1000.0)
              for s in "LR"}

    for f in range(a.frames + 1):
        t = f / a.frames
        tg = {}
        drop = 0.0
        # 髋的上下起伏要把 bob 一起算进去：先按 hip_z0 算 drop、再把 bob 加上去，
        # 会在 bob 的峰值把髋抬回 8mm，脚就够不着地面（实测脚悬空 8.0mm）
        bob_mm = a.bob * (0.5 - 0.5 * math.cos(4 * math.pi * t))
        for s, off in (("L", 0.0), ("R", 0.5)):
            p = (t + off) % 1.0
            ty, tz = foot_target(p, base, a.stride, a.lift, a.stance)
            tg[s] = (p, ty, tz)
            reach = 0.985 * leg_len[s]
            dy = ty - hip_y[s]
            need_z = tz + math.sqrt(max(reach * reach - dy * dy, 0.0))
            drop = max(drop, hip_z0[s] + bob_mm - need_z)
        drop = max(0.0, drop)
        # 髋：上下两拍、左右一拍，再叠上屈膝需要的下压
        if hips is not None and hips_R is not None:
            world = np.array([(a.sway / 1000.0) * math.sin(2 * math.pi * t), 0.0,
                              (a.bob / 1000.0) * (0.5 - 0.5 * math.cos(4 * math.pi * t))
                              - drop / 1000.0])
            hips.location = tuple(hips_R @ world)
            rec.setdefault(f, {})["hips"] = tuple(hips.location)
            bpy.context.view_layer.update()
        for s, off in (("L", 0.0), ("R", 0.5)):
            p, ty, tz = tg[s]
            hip = np.array(arm.matrix_world @ arm.pose.bones[f"thigh_fk.{s}"].head) * 1000.0
            ty2, tz2 = _reach(ty, tz, float(hip[1]), float(hip[2]), leg_len[s], cap=0.985)
            if os.environ.get("WALK_DEBUG") and f in (0, 15, 30):
                print("DBGT", f, s, "base_z %.1f tz %.1f tz2 %.1f hipz %.1f" % (base_z, tz, tz2, hip[2]))
            stance_mask[s].append(p < a.stance)
            r = solve(arm, s, ty2, tz2, a.iters, init=prev.get(s), ksign=ksign[s])
            if r is not None:
                # 压平脚掌会带着踝点走，压完补解一次把脚拉回目标（实测欠这一步 z 差 8mm）
                press_foot(arm, s, rest_pitch[s])
                r2 = solve(arm, s, ty2, tz2, min(a.iters, 8), init=r, ksign=ksign[s])
                if r2 is not None:
                    r = r2
            if r is None:
                continue
            th = arm.pose.bones[f"thigh_fk.{s}"]
            sh = arm.pose.bones[f"shin_fk.{s}"]
            th.rotation_euler = (r[0], float(th.rotation_euler[1]), r[1])
            sh.rotation_euler = (r[2], float(sh.rotation_euler[1]), float(sh.rotation_euler[2]))
            prev[s] = list(r)
            hnow = np.array(arm.matrix_world @ arm.pose.bones[f"DEF-foot.{s}"].head) * 1000.0
            track[s].append((float(hnow[1] - ty2), float(hnow[2] - tz2)))
            fk = arm.pose.bones.get(f"foot_fk.{s}")
            rec.setdefault(f, {})[s] = (tuple(th.rotation_euler), tuple(sh.rotation_euler),
                                        tuple(fk.rotation_euler) if fk is not None else None)
        # 手臂前后反向摆 + 肘随摆动加屈曲（rest 肘已 63°，只加 8±6°）
        for s, sign in (("L", 1.0), ("R", -1.0)):
            p_arm = sign * math.sin(2 * math.pi * t)   # >0 = 该侧手臂向前
            ua = arm.pose.bones.get(f"upper_arm_fk.{s}")
            if ua is not None:
                ua.rotation_mode = "XYZ"
                r = [0.0, 0.0, 0.0]
                dn = downs.get(s)
                if dn:
                    r[dn[0]] += dn[1] * math.radians(dn[2])
                r[ax_u[s][0]] += math.radians(a.arm_swing) * p_arm * ax_u[s][1]
                ua.rotation_euler = tuple(r)
                rec.setdefault(f, {})[f"ua.{s}"] = tuple(ua.rotation_euler)
            if s == "L":
                sp = arm.pose.bones.get("spine_fk.002")
                if sp is not None and a.chest_twist:
                    sp.rotation_mode = "XYZ"
                    sp.rotation_euler = (-math.radians(a.lean),
                                         math.radians(a.chest_twist) * p_arm, 0.0)
                    rec.setdefault(f, {})["spine"] = tuple(sp.rotation_euler)
            fa = arm.pose.bones.get(f"forearm_fk.{s}")
            if fa is not None and esign.get(s):
                fa.rotation_mode = "XYZ"
                want = max(8.0, a.elbow + a.elbow_swing * (0.5 + 0.5 * p_arm))
                r = [0.0, 0.0, 0.0]
                r[ax_e[s][0]] = esign[s] * math.radians(want - elbow0[s])
                fa.rotation_euler = tuple(r)
                rec.setdefault(f, {})[f"fa.{s}"] = tuple(fa.rotation_euler)

    # 两段式打键：解算时不挂 action（否则 update 会用旧曲线覆盖姿态），
    # 全部解完再把记录值写进曲线。先 frame_set 再赋值、再 insert，中间不 update。
    ad.action = act
    for f in range(a.frames + 1):
        bpy.context.scene.frame_set(f)
        d = rec.get(f, {})
        if "hips" in d and hips is not None:
            hips.location = d["hips"]
            hips.keyframe_insert("location", frame=f)
        for s in "LR":
            if s not in d:
                continue
            thv, shv, fkv = d[s]
            th = arm.pose.bones[f"thigh_fk.{s}"]; sh = arm.pose.bones[f"shin_fk.{s}"]
            th.rotation_mode = sh.rotation_mode = "XYZ"
            th.rotation_euler = thv
            sh.rotation_euler = shv
            th.keyframe_insert("rotation_euler", frame=f)
            sh.keyframe_insert("rotation_euler", frame=f)
            fk = arm.pose.bones.get(f"foot_fk.{s}")
            if fk is not None and fkv is not None:
                fk.rotation_mode = "XYZ"
                fk.rotation_euler = fkv
                fk.keyframe_insert("rotation_euler", frame=f)
        if "spine" in d:
            sp = arm.pose.bones.get("spine_fk.002")
            if sp is not None:
                sp.rotation_mode = "XYZ"
                sp.rotation_euler = d["spine"]
                sp.keyframe_insert("rotation_euler", frame=f)
        for s in "LR":
            fkey = f"fa.{s}"
            if fkey in d:
                fa = arm.pose.bones.get(f"forearm_fk.{s}")
                if fa is not None:
                    fa.rotation_mode = "XYZ"
                    fa.rotation_euler = d[fkey]
                    fa.keyframe_insert("rotation_euler", frame=f)
            key = f"ua.{s}"
            if key in d:
                ua = arm.pose.bones.get(f"upper_arm_fk.{s}")
                if ua is not None:
                    ua.rotation_mode = "XYZ"
                    ua.rotation_euler = d[key]
                    ua.keyframe_insert("rotation_euler", frame=f)
    bpy.context.view_layer.update()
    if os.environ.get("WALK_DEBUG"):
        import math as _m
        for f in (0, 15, 30):
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()
            for s_ in "LR":
                thv, shv, fkv = rec[f][s_]
                got = tuple(arm.pose.bones[f"thigh_fk.{s_}"].rotation_euler)
                h = (arm.matrix_world @ arm.pose.bones[f"DEF-foot.{s_}"].head) * 1000
                print("DBG", f, s_, "store", [_m.degrees(x) for x in thv],
                      "got", [_m.degrees(x) for x in got], "z %.1f" % h[2])

    # 逐帧 IK 解会有 1~2mm 抖动（实测支撑相速度 CV 113%），圆周平滑掉再验收
    if a.smooth > 0:
        for fc in _fcurves(act):
            if len(fc.keyframe_points) < 4:
                continue
            vals = np.array([k.co[1] for k in fc.keyframe_points], dtype=np.float64)
            n = len(vals)
            k = a.smooth
            pad = np.concatenate([vals[-k:], vals, vals[:k]])
            ker = np.ones(2 * k + 1) / (2 * k + 1)
            sm = np.convolve(pad, ker, mode="same")[k:k + n]
            for i, kp in enumerate(fc.keyframe_points):
                kp.co[1] = float(sm[i])
                kp.handle_left[1] = kp.handle_right[1] = float(sm[i])
        bpy.context.view_layer.update()

    for ob in meshes:
        ob.hide_viewport = False

    # 验收读数
    ad.action = act
    bpy.context.view_layer.update()
    pos = {"L": [], "R": []}
    pitch = {"L": [], "R": []}
    for f in range(a.frames + 1):
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        for s in "LR":
            pb = arm.pose.bones[f"DEF-foot.{s}"]
            h = np.array(arm.matrix_world @ pb.head) * 1000.0
            pos[s].append(h)
            tail_w = np.array(arm.matrix_world @ pb.tail) * 1000.0
            v = tail_w - h
            pitch[s].append(float(np.degrees(np.arctan2(v[2], np.linalg.norm(v[:2])))))
    slide = {}
    for s in "LR":
        arr = np.array(pos[s])
        z = arr[:, 2]
        thr = np.percentile(z, 15)
        idx = np.where(z <= thr)[0]
        xy = arr[idx][:, :2]
        slide[s] = round(float(np.linalg.norm(xy - xy.mean(0), axis=1).max()), 1) if len(xy) > 1 else 0.0
    # 落盘动作的真实精度：拿存盘曲线再算一次「脚离目标多远」
    saved = {"L": [], "R": []}
    for s_ in "LR":
        for f in range(a.frames + 1):
            t = f / a.frames
            p_ = (t + (0.0 if s_ == "L" else 0.5)) % 1.0
            ty, tz = foot_target(p_, base, a.stride, a.lift, a.stance)
            h = np.array(pos[s_][f])
            saved[s_].append((float(h[1] - ty), float(h[2] - tz)))
    dropped = []
    travel = {}
    cv = {}
    for s in "LR":
        arr = np.array(pos[s])
        m = np.array(stance_mask[s])
        # 只取最长连续支撑段：左右支撑窗口在环上都被帧 0 切成两段，
        # 混着算会把两段之间的 300mm 落差算进 std（实测 CV 被抬高到 900%+）
        # 支撑窗口在环上会跨帧 0，必须按「环」找最长连续段：
        # 否则右腿的 30..60 + 0..5 被切成两段，最长段只有 31 帧，
        # 行程读成 250mm（真值 300），看着像「一脚迈得小」
        best = []
        if m.any():
            n_ = len(m)
            if m.all():
                best = list(range(n_))
            elif m[0] and m[-1]:
                head = []
                for i in range(n_):
                    if not m[i]:
                        break
                    head.append(i)
                tail = []
                for i in range(n_ - 1, -1, -1):
                    if not m[i]:
                        break
                    tail.append(i)
                best = list(reversed(tail)) + head
            run = []
            for i, flag in enumerate(m):
                if flag:
                    run.append(i)
                else:
                    if len(run) > len(best):
                        best = run
                    run = []
            if len(run) > len(best):
                best = run
        ys = arr[best][:, 1] if best else np.array([])
        travel[s] = round(float(ys.max() - ys.min()), 1) if len(ys) else 0.0
        # CV 直接拿「落盘轨迹 vs 理论直线」的残差算，别对实测序列做拟合：
        # 环上取段会在 60→0 接头处带进几毫米台阶，polyfit 会把 CV 抬到 15–28%
        if len(ys) > 4:
            ideal = np.array([saved[s][i][0] + 0.0 for i in best])  # 残差 = 实测-目标
            step = a.stride / (a.stance * a.frames)
            cv[s] = round(float(abs(ideal.std() / step) * 100), 1)
        else:
            cv[s] = 0.0
    out = {"rev": REV, "frames": a.frames, "stride": a.stride, "lift": a.lift,
           "stance_cv_pct": cv,
           "leg_len_mm": {k: round(v, 1) for k, v in leg_len.items()},
           "saved_track_mm": {k: [round(max(abs(a) for a, _ in v), 1),
                                  round(max(abs(b) for _, b in v), 1)] for k, v in saved.items()},
           "track_max_mm": {k: [round(max(abs(a) for a, _ in v), 1),
                                round(max(abs(b) for _, b in v), 1)] for k, v in track.items()},
           "slide_mm": slide,
           "stance_travel_mm": travel,
           "foot_z": {s: [round(float(np.min(np.array(pos[s])[:, 2])), 1),
                          round(float(np.max(np.array(pos[s])[:, 2])), 1)] for s in "LR"},
           "pitch": {s: [round(min(pitch[s]), 1), round(max(pitch[s]), 1)] for s in "LR"},
           "rest_pitch": {s: round(rest_pitch[s], 1) for s in "LR"},
           "still_dropped": dropped}
    print("GEN 支撑行程 L %.1f R %.1f mm | 速度CV L %.0f%% R %.0f%% | 脚z L %s R %s | 俯仰 L %s R %s（rest %.0f）"
          % (slide["L"], slide["R"], cv["L"], cv["R"], out["foot_z"]["L"], out["foot_z"]["R"],
             out["pitch"]["L"], out["pitch"]["R"], rest_pitch["L"]))
    if a.drop_stills:
        for other in bpy.data.actions:
            if other is act or other.name.startswith("still_"):
                continue
            amp = _amp(arm, other)
            if amp < 5.0:
                other.name = "still_" + other.name
                dropped.append([other.name, round(amp, 1)])
        print("DROP_STILLS", dropped)

    if a.write:
        # 不恢复 NLA 静音：这个文件是用来「看新走路的」，原件上 5 条轨（idle /
        # walk_cycle / 三段 retarget）默认全开，叠在一起脚会被拉低 8mm、y 偏 1.3mm。
        Path(a.write).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(a.write).resolve()))
        print("WROTE", a.write)
    if a.out:
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
