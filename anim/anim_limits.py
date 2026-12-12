# -*- coding: utf-8 -*-
"""anim_limits.py — 动作可用性体检：关节角有没有超限、左右腿是不是同相、骨头有没有被拉长

    blender -b asset.blend --python anim_limits.py -- [--clip walk_cycle,idle] [--out r.json] [--strict]

为什么要有（docs/765）：`anim_playback` 只回答「动没动、脚抬没抬」。可是「脚抬了 83.8mm」
不等于「动作能用」——真正会让美术一眼毙掉的是这几样：

  - **反关节**：膝/肘往反方向折（LBS 会把膝盖反向压成折纸）；
  - **超范围**：髋屈曲过 140°、踝背屈过 45°，出来是「骨折姿势」；
  - **同相**：两条腿的膝角相关系数 +1.0（一起抬一起落 = 蹦，不是走）；
  - **拉长**：`Stretch To` 让骨长变化（脚踩地却把小腿拉长 5%）。

2026-12-05 实测丛雨存盘件：`walk_cycle` 的膝 ROM 只有 **0.3°**、左右相关系数 **+1.00**
——整段是一个冻住的姿势；修好 IK_FK 后变成 ROM **25.0°**、相关 **-0.68**（真正交替）。
所以「动没动」之后必须再判一次「动得对不对」。

判定（每段 clip 一个）：
  `FROZEN`           标记点幅度 < 5mm（等于静止）
  `NEAR_STATIC`      幅度 < 20mm（只抖了十几毫米，角度别当反关节）
  `LIMIT_VIOLATION`  膝/肘反关节，或髋/踝超解剖范围
  `WRONG_PHASE`      双腿各自 ROM > 5° 但相关系数 > 0（同相）
  `OK`

口径：角度都是**相对 rest** 的屈曲增量，膝/肘用铰链轴定符号（正=屈）。
骨长变化取 thigh/shin 四根骨，>2% 记 `STRETCH`（单独标记，不覆盖主判定）。
"""
import argparse
import json
import sys
from pathlib import Path

try:                      # 纯函数要给 selftest 用
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
import os, sys
from rig.rig_names import resolver

sys.path.insert(0, str(Path(__file__).resolve().parent))
from riglib import bind_action, clear_pose, pick_armature  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()

REV = 1

# 解剖阈（相对 rest 的增量，度）。宽到只抓「明显不可能」，不抓「跳得丑」。
LIMITS = {
    "knee": (-3.0, 150.0),     # 负 = 反关节
    # 肘按**绝对角**判（0 = 直臂）。按「相对 rest 的增量」判是错的：本库的
    # bind 肘就是 63°（丛雨/芳乃/芦花/莲 四件实测），腿一抬 -3° 下界立刻把
    # 「把手放下来」当成过伸（docs/771）。
    "elbow": (0.0, 158.0),
    "hip": (-40.0, 140.0),
    "ankle": (-45.0, 60.0),
}
STRETCH_TOL = 0.02             # 骨长变化 2%
FROZEN_ROM = 1.0               # 全关节 ROM < 1° ⇒ 冻住
PHASE_MIN_ROM = 5.0            # 判相位至少要动 5°
PHASE_BAD = 0.0                # 相关系数 > 0 ⇒ 同相


def joint_verdict(ranges, phase=None, stretch=0.0, root_mm=0.0, amp_mm=999.0):
    """ranges: {joint: (min, max)}，均为**相对 rest** 的屈曲增量。

    `LIMIT_VIOLATION` 优先：真反关节/真超范围比「僵硬」更严重。
    `RIGID` 专指「整体在动、关节一寸没弯」——rtt 重定向只搬了 root 的典型形态。
    """
    if amp_mm < 5.0:              # 整段几乎没有位移：不是「僵」，是「没在动」
        return "FROZEN"
    if amp_mm < 20.0:             # 只抖了十几毫米：角度抄到 -5° 也别当反关节
        return "NEAR_STATIC"
    for j, (lo, hi) in LIMITS.items():
        if j not in ranges:
            continue
        mn, mx = ranges[j]
        if mn < lo or mx > hi:
            return "LIMIT_VIOLATION"
    roms = [mx - mn for mn, mx in ranges.values()]
    top = max(roms) if roms else 0.0
    if top < FROZEN_ROM:          # 整体在动、关节一寸没弯
        return "RIGID"
    if phase is not None and phase > PHASE_BAD and top > PHASE_MIN_ROM:
        return "WRONG_PHASE"
    return "OK"


def _args(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--clip", default="", help="逗号分隔 action 子串；空=全部")
    ap.add_argument("--out", default=None)
    ap.add_argument("--strict", action="store_true", help="有非 OK ⇒ 退出码 3")
    return ap.parse_args(argv)


def _vec(arm, pb):
    m = arm.matrix_world
    return np.array((m @ pb.tail) - (m @ pb.head), dtype=np.float64)


def _ang(a, b):
    c = float(np.dot(a, b) / max(1e-9, np.linalg.norm(a) * np.linalg.norm(b)))
    return float(np.degrees(np.arccos(np.clip(c, -1.0, 1.0))))


def _hinge(arm, pb):
    """铰链轴：按语义给固定世界轴，避免混音骨 roll 不统一导致符号翻转。

    2026-12-09：原实现取 `pb.matrix` 的第 0 列（骨本地 X）。Rigify 的 DEF 骨本地 X 正好是
    铰链轴，而 mixamo 类骨的前后摆落在本地 **Z**（实测茉子制服 UpLeg/Leg），于是同一段
    动作左右腿被算成 `膝 −38..38`。腿在矢状面（x–z）屈伸 ⇒ 轴取世界 Y；臂在水平面
    摆动 ⇒ 轴取世界 Z。都没命中时回落到原「本地 X」。
    """
    name = pb.name.split(":")[-1]
    if any(k in name for k in ("UpLeg", "thigh", "thigh_fk", "Leg", "shin", "shin_fk")):
        return np.array([0.0, 1.0, 0.0])
    if any(k in name for k in ("Arm", "upper_arm", "forearm", "ForeArm", "Hand", "hand")):
        return np.array([0.0, 0.0, 1.0])
    if any(k in name for k in ("Foot", "foot", "Toe", "toe")):
        return np.array([0.0, 1.0, 0.0])
    return np.array(arm.matrix_world @ pb.matrix, dtype=np.float64)[:3, 0]


def _signed(arm, a, b, pb):
    s = float(np.sign(np.dot(np.cross(a, b), _hinge(arm, pb)))) or 1.0
    return s * _ang(a, b)


def _bones(arm, side):
    """骨名族解析（2026-12-09）：Rigify `DEF-*` 与 mixamo `mixamorig:*` 两族都认。

    原先写死 `DEF-thigh.L` 等，mixamo 类骨架 _bones 返回空 dict，measure 输出全 0、
    判成 FROZEN（实测 fk_v1 被误判）。
    """
    d = {}
    r = resolver(arm)
    for key, sem in (("thigh", "thigh"), ("shin", "shin"), ("foot", "foot"),
                     ("upper", "upper"), ("fore", "fore")):
        name = r(sem, side)
        if name and name in arm.pose.bones:
            d[key] = arm.pose.bones[name]
    return d


def rest_angles(arm, sides):
    """rest 姿态下各关节的原始角（作为 0 基准）。

    必须先把 action 摘掉再清姿态：`matrix_basis.identity()` 之后只要还有 action，
    depsgraph 一更新就把当前帧的曲线值写回来，基准变成「上一段 clip 的末帧」——
    实测同一条 walk 会从 0..25° 漂成 -25..25°（差 25°，正好是 walk 的屈曲中位）。
    """
    if arm.animation_data:
        arm.animation_data.action = None
    clear_pose(arm, keep_mode=True)
    bpy.context.view_layer.update()
    out = {}
    for side in sides:
        b = _bones(arm, side)
        if not b:
            continue
        out[side] = {
            "knee": _signed(arm, _vec(arm, b["thigh"]), _vec(arm, b["shin"]), b["shin"]),
            "ankle": _signed(arm, _vec(arm, b["shin"]), _vec(arm, b["foot"]), b["foot"]),
            "elbow": _signed(arm, _vec(arm, b["upper"]), _vec(arm, b["fore"]), b["fore"]),
            "hip": _signed(arm, _vec(arm, b["thigh"]), np.array([0.0, 0.0, -1.0]), b["thigh"]),
        }
    return out


def measure(arm, act, sides=("L", "R")):
    base = rest_angles(arm, sides)
    bind_action(arm, act)
    f0, f1 = (int(round(x)) for x in act.frame_range)
    per_side = {s: {k: [] for k in ("knee", "ankle", "elbow", "hip")} for s in sides}
    rest_len = {}
    for side in sides:
        b = _bones(arm, side)
        rest_len[side] = {k: float(np.linalg.norm(_vec(arm, pb)))
                          for k, pb in b.items() if k in ("thigh", "shin")}
    stretch = 0.0
    root = arm.pose.bones.get(resolver(arm)("hips", "L") or "hips")
    r = resolver(arm)
    marks = [arm.pose.bones[n] for n in (r("hand", "L"), r("hand", "R"), r("foot", "L"),
                                         r("foot", "R"), r("head", "L"))
             if n and n in arm.pose.bones]
    mpos = []
    root_pos = []
    for f in range(f0, f1 + 1):
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        if root is not None:
            root_pos.append(np.array(arm.matrix_world @ root.head, dtype=np.float64))
        if marks:
            mpos.append(np.array([np.array(arm.matrix_world @ pb.head, dtype=np.float64)
                                  for pb in marks]))
        for side in sides:
            b = _bones(arm, side)
            if not b:
                continue
            per_side[side]["knee"].append(
                _signed(arm, _vec(arm, b["thigh"]), _vec(arm, b["shin"]), b["shin"])
                - base[side]["knee"])
            per_side[side]["ankle"].append(
                _signed(arm, _vec(arm, b["shin"]), _vec(arm, b["foot"]), b["foot"])
                - base[side]["ankle"])
            per_side[side]["elbow"].append(
                _signed(arm, _vec(arm, b["upper"]), _vec(arm, b["fore"]), b["fore"]))
            per_side[side]["hip"].append(
                _signed(arm, _vec(arm, b["thigh"]), np.array([0.0, 0.0, -1.0]), b["thigh"])
                - base[side]["hip"])
            for key in ("thigh", "shin"):
                if key in b and rest_len[side].get(key):
                    cur = float(np.linalg.norm(_vec(arm, b[key])))
                    stretch = max(stretch, abs(cur / rest_len[side][key] - 1.0))
    ranges = {j: (min(v for s in per_side.values() for v in s[j]),
                  max(v for s in per_side.values() for v in s[j]))
              for j in ("knee", "elbow", "hip", "ankle")
              if any(s[j] for s in per_side.values())}
    phase = None
    if len(sides) == 2 and len(per_side["L"]["knee"]) > 2:
        kl, kr = per_side["L"]["knee"], per_side["R"]["knee"]
        if np.std(kl) > 1e-6 and np.std(kr) > 1e-6:
            phase = float(np.corrcoef(kl, kr)[0, 1])
    root_mm = 0.0
    if len(root_pos) > 1:
        p = np.array(root_pos)
        root_mm = float(np.linalg.norm(p - p[0], axis=1).max() * 1000)
    amp_mm = 0.0
    if len(mpos) > 1:
        mp = np.array(mpos)                       # (帧, 标记, 3)
        amp_mm = float(np.linalg.norm(mp - mp.mean(axis=0), axis=2).max() * 1000)
    return ranges, phase, stretch, root_mm, amp_mm


def main(argv=None):
    if argv is None:
        argv = sys.argv
        argv = argv[argv.index("--") + 1:] if "--" in argv else []
    a = _args(argv)
    if bpy is None:
        print("NO_BPY（本脚本要在 blender -b 里跑）")
        return 2
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE")
        return 2
    ad = arm.animation_data
    if ad is None:
        print("NO_ANIM")
        return 0
    nla = [(t, t.mute) for t in (ad.nla_tracks or [])]
    for t, _ in nla:
        t.mute = True
    want = [c.strip().lower() for c in a.clip.split(",") if c.strip()]
    acts = [x for x in bpy.data.actions if not want or any(w in x.name.lower() for w in want)]
    rows = []
    for act in acts:
        clear_pose(arm, keep_mode=True)
        ranges, phase, stretch, root_mm, amp_mm = measure(arm, act)
        v = joint_verdict(ranges, phase, stretch, root_mm, amp_mm)
        row = {"clip": act.name, "verdict": v,
               "km": [round(x, 1) for x in ranges.get("knee", (0, 0))],
               "em": [round(x, 1) for x in ranges.get("elbow", (0, 0))],
               "hm": [round(x, 1) for x in ranges.get("hip", (0, 0))],
               "am": [round(x, 1) for x in ranges.get("ankle", (0, 0))],
               "phase": None if phase is None else round(phase, 2),
               "stretch": round(100 * stretch, 2),
               "root_mm": round(root_mm, 1), "amp_mm": round(amp_mm, 1)}
        rows.append(row)
        print("CLIP %-22s 膝%-14s 肘%-14s 髋%-14s 踝%-14s LR%+.2f 幅度%.0fmm 骨长%.2f%% → %s"
              % (act.name, f"{row['km'][0]:.0f}..{row['km'][1]:.0f}",
                 f"{row['em'][0]:.0f}..{row['em'][1]:.0f}",
                 f"{row['hm'][0]:.0f}..{row['hm'][1]:.0f}",
                 f"{row['am'][0]:.0f}..{row['am'][1]:.0f}",
                 row["phase"] if row["phase"] is not None else 0.0, row["amp_mm"],
                 row["stretch"], v))
    for t, m in nla:
        t.mute = m
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps({"rev": REV, "arm": arm.name, "clips": rows},
                                          ensure_ascii=False, indent=2), encoding="utf-8")
        print("OUT", a.out)
    if a.strict and any(r["verdict"] != "OK" for r in rows):
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
