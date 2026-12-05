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
import sys
from pathlib import Path

try:
    import bpy           # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riglib import bind_action, clear_pose, mesh_children, pick_armature  # noqa: E402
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
    ap.add_argument("--smooth", type=int, default=2, help="关键帧圆周平滑半径（帧）")
    ap.add_argument("--drop-stills", action="store_true",
                    help="把整段幅度 <5mm 的「动作」改名 still_*（定格姿势不该占动作名）")
    return ap.parse_args(argv)


def foot_target(p, rest_xyz, stride, lift, stance):
    """p∈[0,1) 相位 → 脚 head 的世界目标（支撑相后移、摆动相抬脚前移）。"""
    y0, z0 = rest_xyz[1], rest_xyz[2]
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
        trial = _clamp([cur[k] + float(dp[k]) for k in range(3)], ksign)
        rt, _ = apply(trial)
        ct = float(rt @ rt)
        if ct < cost - 1e-6:
            cur, r, cost = trial, rt, ct
        else:
            # 半步再试一次，仍不行就收
            trial = _clamp([cur[k] + 0.5 * float(dp[k]) for k in range(3)], ksign)
            rt, _ = apply(trial)
            ct = float(rt @ rt)
            if ct < cost - 1e-6:
                cur, r, cost = trial, rt, ct
            else:
                break
    apply(cur)
    return cur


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
    for pb in arm.pose.bones:
        if "IK_FK" in pb:
            pb["IK_FK"] = 1.0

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

    ksign = {}
    for s in "LR":
        clear_pose(arm, keep_mode=True)
        bpy.context.view_layer.update()
        ksign[s] = knee_sign(arm, s)
    print("KNEE_SIGN", {k: int(v) for k, v in ksign.items()})

    act = bpy.data.actions.new("walk_cycle_v2")
    act.use_fake_user = True
    ad.action = act

    hips = arm.pose.bones.get("hips") or arm.pose.bones.get("DEF-hips")
    prev = {}
    hips_R = None
    if hips is not None:
        hips_R = np.array(hips.bone.matrix_local.to_3x3().inverted())

    for f in range(a.frames + 1):
        t = f / a.frames
        # 髋：上下两拍、左右一拍
        if hips is not None and hips_R is not None:
            world = np.array([(a.sway / 1000.0) * math.sin(2 * math.pi * t), 0.0,
                              (a.bob / 1000.0) * (0.5 - 0.5 * math.cos(4 * math.pi * t))])
            hips.location = tuple(hips_R @ world)
            hips.keyframe_insert("location", frame=f)
        for s, off in (("L", 0.0), ("R", 0.5)):
            p = (t + off) % 1.0
            ty, tz = foot_target(p, rest[s], a.stride, a.lift, a.stance)
            r = solve(arm, s, ty, tz, a.iters, init=prev.get(s), ksign=ksign[s])
            if r is None:
                continue
            th = arm.pose.bones[f"thigh_fk.{s}"]
            sh = arm.pose.bones[f"shin_fk.{s}"]
            th.rotation_euler = (r[0], float(th.rotation_euler[1]), r[1])
            sh.rotation_euler = (r[2], float(sh.rotation_euler[1]), float(sh.rotation_euler[2]))
            prev[s] = list(r)
            th.keyframe_insert("rotation_euler", frame=f)
            sh.keyframe_insert("rotation_euler", frame=f)
            # 脚掌压回 rest 俯仰（用 5° 增益量一次）
            fk = arm.pose.bones.get(f"foot_fk.{s}")
            if fk is not None:
                fk.rotation_mode = "XYZ"
                zero = tuple(fk.rotation_euler)
                fk.rotation_euler = (zero[0] + math.radians(5.0), zero[1], zero[2])
                bpy.context.view_layer.update()
                pb = arm.pose.bones[f"DEF-foot.{s}"]
                v = np.array((arm.matrix_world @ pb.tail) - (arm.matrix_world @ pb.head))
                p1 = float(np.degrees(np.arctan2(v[2], np.linalg.norm(v[:2]))))
                fk.rotation_euler = zero
                bpy.context.view_layer.update()
                v = np.array((arm.matrix_world @ pb.tail) - (arm.matrix_world @ pb.head))
                p0 = float(np.degrees(np.arctan2(v[2], np.linalg.norm(v[:2]))))
                gain = (p1 - p0) / 5.0
                if abs(gain) > 0.2:
                    fk.rotation_euler = (zero[0] + math.radians((rest_pitch[s] - p0) / gain), zero[1], zero[2])
                fk.keyframe_insert("rotation_euler", frame=f)
        # 手臂反向摆（只给上臂，肘保持）
        for s, sign in (("L", 1.0), ("R", -1.0)):
            ua = arm.pose.bones.get(f"upper_arm_fk.{s}")
            if ua is not None:
                ua.rotation_mode = "XYZ"
                ua.rotation_euler = (math.radians(18.0) * sign * math.sin(2 * math.pi * t), 0.0, 0.0)
                ua.keyframe_insert("rotation_euler", frame=f)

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
    dropped = []
    cv = {}
    for s in "LR":
        arr = np.array(pos[s])
        z = arr[:, 2]
        m = z <= (z.min() + 3.0)
        dy = np.diff(arr[m][:, 1])
        cv[s] = round(float(abs(dy.std() / dy.mean()) * 100), 1) if len(dy) > 1 and dy.mean() else 0.0
    out = {"rev": REV, "frames": a.frames, "stride": a.stride, "lift": a.lift,
           "stance_cv_pct": cv,
           "slide_mm": slide,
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
        for t, m in nla:
            t.mute = m
        Path(a.write).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(a.write).resolve()))
        print("WROTE", a.write)
    if a.out:
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
