# -*- coding: utf-8 -*-
"""anim_playback.py — 动作「真能播吗」播后体检（上半身动、下半身不动那类假动画）

    blender -b asset.blend --python anim_playback.py -- [--out r.json] [--clip walk_cycle,idle]
                                                         [--fix --write out.blend] [--strict]

为什么要有（docs/764）：`asset.json` 里记着 5 段动作名，`docs/102` 也写着「IK_FK=1.0 否则 FK 键
被 Rigify IK 吞成假动画」，但**没有任何一步去验播出来的结果**。2026-12-05 实测丛雨：
`walk_cycle` 在存盘态（IK_FK=0.0）播到第 60 帧，**脚 z 摆幅 0.0mm、腿部顶点 0.0mm、
只有手臂和躯干动了 106mm**——即「走路时手在摆、腿没动」。这不是权重问题，
是 FK 键打给了 IK 模式下的 `thigh_fk/shin_fk`。

本脚本只做三件事，且只读：
1. 逐 action 报「slot 归谁 / 能不能绑 / 通道几条 / 打了哪几根骨」；
2. **按存盘 IK_FK 播一遍**，分别量腿、臂、整体的顶点最大位移与脚骨 z 摆幅；
3. 给判定：`NO_BIND` / `DEAD` / `ARMS_ONLY` / `PLAYS` / `NO_LEG_CHANNELS`。

`--fix` 是唯一的写路径：IK_FK 四个开关置 1.0 并打常量键、slot 标识符改成 `OB<骨架名>`，
**另存**到 `--write`（绝不原地覆盖交付件）。修完当场复测，打 `AFTER` 行，让「修好了」有数。

口径提示：腿/臂是按**主导顶点组**分的（thigh/shin/foot/toe vs upper_arm/forearm/hand/palm/
shoulder/thumb/f_*）。同一 action 换骨架播，轴不同源，读数不可跨件横比（docs/762 同款）。
"""
import argparse
import json
import math
import sys
from pathlib import Path

try:                      # 纯函数（slot 名/分区/判定）要给 selftest 用，不能硬依赖 bpy
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover - 只在 Blender 外用得到
    bpy = None
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riglib import (bind_action, clear_pose, iter_fcurves, mesh_children,  # noqa: E402
                    pick_armature)
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

REV = 1
LEG_KEYS = ("thigh", "shin", "calf", "foot", "toe", "leg")
ARM_KEYS = ("upper_arm", "forearm", "hand", "palm", "thumb", "shoulder", "f_", "clavicle")


def wanted_slot(arm_name):
    """Blender 4.4+ 对象级 slot 标识符：`OB` + 对象名（跨件复制后常指向旧骨架）。"""
    return "OB" + arm_name


def classify_group(name):
    """顶点组名 → 身区分区（唯一判据，测试钉住）。"""
    low = name.lower()
    if any(k in low for k in LEG_KEYS):
        return "leg"
    if any(k in low for k in ARM_KEYS):
        return "arm"
    return "torso"


def verdict(leg_mm, arm_mm, has_leg_channels, foot_swing=None, eps=1.0, lift_eps=5.0):
    """位移 → 判定。阈值 1mm：低于它就是没动（不是「动得小」）。

    `NO_LEG_CHANNELS` 不是罪名：idle 本来就只打 5 根上身骨，腿不动是对的。
    真正要红的是「打了腿骨却腿不动」⇒ `ARMS_ONLY`（walk 存盘态实测就是这条）。
    """
    if leg_mm <= eps and arm_mm <= eps:
        return "DEAD"
    if has_leg_channels and leg_mm <= eps:
        return "ARMS_ONLY"
    if has_leg_channels and foot_swing is not None and foot_swing < lift_eps:
        return "NO_LIFT"      # 腿在动、脚不离地：走路的头号「感人」形态
    return "PLAYS"


def _args(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--clip", default="", help="只测这些 action（逗号分隔，子串匹配）")
    ap.add_argument("--fix", action="store_true", help="IK_FK→1.0 + slot 改名，需配 --write")
    ap.add_argument("--write", default=None, help="修完另存路径（.blend）；缺省不许写")
    ap.add_argument("--strict", action="store_true", help="有非 PLAYS 的 clip ⇒ 退出码 3")
    ap.add_argument("--step", type=int, default=2)
    return ap.parse_args(argv)


def _mesh_points(meshes):
    """所有网格的世界坐标快照。"""
    out = []
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    for ob in meshes:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        co = np.empty(len(me.vertices) * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        eo.to_mesh_clear()
        co = co.reshape(-1, 3)
        mw = np.array(ob.matrix_world, dtype=np.float64)
        out.append(co @ mw[:3, :3].T + mw[:3, 3])
    return np.concatenate(out, axis=0)


def _vertex_zones(meshes):
    """每顶点身区（主导顶点组决定），与 _mesh_points 的拼接顺序一致。"""
    zones = []
    for ob in meshes:
        names = {g.index: g.name for g in ob.vertex_groups}
        for v in ob.data.vertices:
            best, bw = None, -1.0
            for g in v.groups:
                if g.weight > bw:
                    best, bw = g.group, g.weight
            zones.append(classify_group(names.get(best, "")))
    return np.array(zones)


def _clip_bones(act):
    bones = set()
    for fc in iter_fcurves(act):
        dp = fc.data_path
        if dp.startswith('pose.bones["'):
            bones.add(dp.split('"')[1])
    return sorted(bones)


def _ikfk_switches(arm):
    return [pb for pb in arm.pose.bones if "IK_FK" in pb]


def _set_ikfk(arm, val):
    switched = []
    for pb in _ikfk_switches(arm):
        if abs(float(pb["IK_FK"]) - val) > 1e-6:
            pb["IK_FK"] = val
            switched.append(pb.name)
    return switched


def measure(arm, meshes, act, zones, foot_bone, step):
    """绑 act 播一遍，返回位移读数（按当前 IK_FK，不改）。"""
    ad, slot = bind_action(arm, act)
    if slot is None:
        return {"bindable": False, "slot": None, "target_id": None, "max_mm": 0.0,
                "leg_mm": 0.0, "arm_mm": 0.0, "foot_swing_mm": 0.0,
                "verdict": "NO_BIND", "frames": 0}
    ad.action = None
    # keep_mode=True：clear_pose 默认把四元数骨改成 XYZ，rotation_quaternion 通道当场失效
    # （riglib 文档里写着的坑，2026-12-05 又踩一次：全 0 假读数）
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    rest = _mesh_points(meshes)
    bind_action(arm, act)       # 清过姿态后 slot 对象会失效，必须重新绑一次
    f0, f1 = (int(round(x)) for x in act.frame_range)
    leg = arm_max = worst = 0.0
    fz = []
    n = 0
    for f in range(f0, f1 + 1, max(1, step)):
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        d = np.linalg.norm(_mesh_points(meshes) - rest, axis=1) * 1000.0
        worst = max(worst, float(d.max()))
        if (zones == "leg").any():
            leg = max(leg, float(d[zones == "leg"].max()))
        if (zones == "arm").any():
            arm_max = max(arm_max, float(d[zones == "arm"].max()))
        if foot_bone:
            fz.append(float((arm.matrix_world @ arm.pose.bones[foot_bone].head).z * 1000))
        n += 1
    bones = _clip_bones(act)
    # 腿通道判据：打了腿骨，或打了 *_fk 控制骨（控制骨摆腿，名字里没有 thigh/shin）
    has_leg = any(any(k in b.lower() for k in LEG_KEYS) or b.lower().endswith("_fk")
                  for b in bones)
    return {
        "bindable": True,
        "leg_channels": has_leg,
        "slot": getattr(slot, "identifier", None),
        "target_id": getattr(getattr(slot, "target_id", None), "name", None),
        "channels": sum(1 for _ in iter_fcurves(act)),
        "bones": bones,
        "max_mm": round(worst, 1),
        "leg_mm": round(leg, 1),
        "arm_mm": round(arm_max, 1),
        "foot_swing_mm": round(max(fz) - min(fz), 1) if fz else None,
        "verdict": verdict(leg, arm_max, has_leg,
                           (max(fz) - min(fz)) if fz else None),
        "frames": n,
    }


def main(argv=None):
    if argv is None:
        argv = sys.argv
        argv = argv[argv.index("--") + 1:] if "--" in argv else []
    a = _args(argv)
    if a.fix and not a.write:
        print("NEED_WRITE_PATH")
        return 2
    if bpy is None:
        print("NO_BPY（本脚本要在 blender -b 里跑）")
        return 2
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE")
        return 2
    meshes = mesh_children(arm)
    if not meshes:
        print("NO_MESH_CHILD")
        return 2
    zones = _vertex_zones(meshes)
    foot = next((b for b in ("DEF-foot.L", "foot.L", "foot_fk.L") if b in arm.pose.bones), None)
    # NLA 里还叠着 rtt 重定向片段；不静音的话它盖在 action 上，两段 clip 量出同一组数
    ad = arm.animation_data
    nla_state = [(t, t.mute) for t in (ad.nla_tracks or [])] if ad else []
    for t, _ in nla_state:
        t.mute = True
    ik_saved = {pb.name: round(float(pb["IK_FK"]), 2) for pb in _ikfk_switches(arm)}
    print(f"ARM {arm.name} 骨{len(arm.data.bones)} 网格{len(meshes)} IKFK存盘{ik_saved}")

    want = [c.strip().lower() for c in a.clip.split(",") if c.strip()]
    acts = [x for x in bpy.data.actions if not want or any(w in x.name.lower() for w in want)]
    if not acts:
        print("NO_CLIP")
        return 2

    rows = []
    for act in acts:
        r = measure(arm, meshes, act, zones, foot, a.step)
        r["name"] = act.name
        r["ikfk_saved"] = ik_saved
        rows.append(r)
        print("CLIP %-22s ch=%-4s slot=%-16s 目标=%-12s 腿=%6.1f 臂=%6.1f 脚摆=%6s → %s"
              % (act.name, r.get("channels", "-"), r.get("slot"), r.get("target_id") or "悬空",
                 r["leg_mm"], r["arm_mm"], r["foot_swing_mm"], r["verdict"]))

    fixed = None
    renamed = []
    if a.fix:
        switched = _set_ikfk(arm, 1.0)
        for act in acts:
            for s in getattr(act, "slots", []) or []:
                if getattr(s, "target_id", None) is None and \
                        getattr(s, "identifier", "") != wanted_slot(arm.name):
                    old = s.identifier
                    s.identifier = wanted_slot(arm.name)
                    renamed.append(f"{act.name}:{old}->{s.identifier}")
        print(f"FIX IK_FK→1.0（{len(switched)} 个开关）slot 改名 {len(renamed)} 个")
        fixed = []
        for act in acts:
            r = measure(arm, meshes, act, zones, foot, a.step)
            r["name"] = act.name
            fixed.append(r)
            print("AFTER %-21s ch=%-4s slot=%-16s 腿=%6.1f 臂=%6.1f 脚摆=%6s → %s"
                  % (act.name, r.get("channels", "-"), r.get("slot"),
                     r["leg_mm"], r["arm_mm"], r["foot_swing_mm"], r["verdict"]))
        for t, m in nla_state:
            t.mute = m
        Path(a.write).parent.mkdir(parents=True, exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(a.write).resolve()))
        print("WROTE", a.write)

    out = {"rev": REV, "arm": arm.name, "ikfk_saved": ik_saved,
           "clips": rows, "clips_after_fix": fixed,
           "renamed": renamed if a.fix else []}
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        print("OUT", a.out)
    if a.strict and any(r["verdict"] != "PLAYS" for r in rows):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
