"""anim_lib_apply.py — 把 animlib 的 clip JSON 装到任意自家骨架上（动画库第二步）

    blender -b 资产.blend --python _rigcheck/animlib_apply.py -- \\
        --clip _animlib/clips/afraid.json --out out.blend [--armature NAME] [--name 后缀]

为什么不直接复用 rtt_tripo（FBX 直转）：
  rtt_tripo 要吃源 FBX + 手工 map.json，map 是按某一套 DEF 编号写死的（`115` 芦花版）。
  12 个资产的 Rigify DEF 链长度各不相同（spine.000–.006 / .000–.005 …），写死就不可复用。
  这里改成**按解剖族 + 左右侧 + 链内高度比例**自动解析，clips 里存稀疏旋转增量 + 完整 rest 骨架（rest_bones），
  应用时不必带源骨架和源网格；映射按完整 rest 骨架做，不能按哪些骨在动推解剖位置。

映射规则（全部打印，可肉眼核）：
  - 脊柱族（Root/Hip/Pelvis/Waist/Spine**/Neck**/Head）：源与目标各按 rest 高度排序，
    源第 i 个取目标 round(i·(n_t−1)/(n_s−1))——链长不等时按比例对位，不做 1:1 硬配
  - 四肢族：按族 + 左右侧唯一命中（source `L_Calf` → target `DEF-shin.L` 走别名表）
  - 多源映射到同一目标：旋转相乘复合（`d = d_已有 @ d_新`），并打印 COLLIDE
  - `Root` 也参与脊柱映射（实测 afraid 里 Root 有 24.3° 全身倾，丢了整段就没了）

用法后必须验：`anim_probe.py` 逐帧形变 + NLA 静音（`115` 坑 2）。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402

import json
import math
import re
import sys
from pathlib import Path

import bpy
from mathutils import Quaternion

# 目标骨架（Rigify DEF 链）与源骨架（Tripo UE 风格）的族别名
FAMILY_ALIAS = {
    "upperarm": ("upper_arm", "upperarm"),
    "forearm": ("forearm", "lowerarm", "lower_arm"),
    "hand": ("hand",),
    "clavicle": ("shoulder", "clavicle"),
    "thigh": ("thigh", "upperleg", "upper_leg"),
    "calf": ("shin", "calf", "lowerleg", "lower_leg"),
    "foot": ("foot",),
    "toe": ("toe",),
}
SPINE_KEYS = ("spine", "hips", "hip", "pelvis", "waist", "chest", "torso",
              "neck", "head", "root")


def classify(name: str):
    """→ (族, 侧) ；族为 'spine' 表示走高度比例，'other' 表示不映射。

    顺序要紧：脊柱族先判——否则 `NeckTwist01` 会被下面的 helper 规则当 twist 骨扔掉
    （Tripo 的颈骨就叫 NeckTwist，它不是扭转代偿骨，是唯一的颈骨）。
    """
    low = name.lower()
    if any(k in low for k in ("spine", "hips", "hip", "pelvis", "waist", "chest",
                              "torso", "neck", "head", "root")):
        side = ""
        if low.endswith(".l") or "_l" in low:
            side = "L"
        elif low.endswith(".r") or "_r" in low:
            side = "R"
        return "spine", side
    if any(k in low for k in ("twist", "tweak", "roll", "ik", "mch-", "vis_", "wgt-")):
        return "helper", ""
    side = ""
    if low.endswith(".l") or low.startswith("l_") or "_l" in low:
        side = "L"
    if low.endswith(".r") or low.startswith("r_") or "_r" in low:
        side = "R"
    for fam, keys in FAMILY_ALIAS.items():
        if any(k in low for k in keys):
            return fam, side
    return "other", side


def argv():
    a = _argv()
    if "--clip" not in a or "--out" not in a:
        print("用法: --clip <json> --out <blend> [--armature NAME] [--name 后缀]", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    return {
        "clip": Path(a[a.index("--clip") + 1]),
        "out": Path(a[a.index("--out") + 1]),
        "arm": a[a.index("--armature") + 1] if "--armature" in a else None,
        "suffix": a[a.index("--name") + 1] if "--name" in a else "retarget",
    }


def pick_armature(want: str | None):
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        print("场景里没有骨架", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    if want:
        hit = next((o for o in arms if o.name == want), None)
        if hit is None:
            print(f"找不到骨架 {want}；有：{[o.name for o in arms]}", file=sys.stderr)
            raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
        return hit
    # 优先 DEF- 骨最多的（Rigify 交付骨架），metarig 与导入的源骨架都会少
    return max(arms, key=lambda o: sum(1 for b in o.data.bones if b.name.startswith("DEF-")))


def rest_height(bone, z0, span):
    return (bone.head_local.z - z0) / span if span else 0.0


def build_map(src_bones: list[str], tgt_arm, src_z=None):
    bones = [b for b in tgt_arm.data.bones if b.name.startswith("DEF-")] or list(tgt_arm.data.bones)
    zs = [b.head_local.z for b in bones]
    z0, z1 = min(zs), max(zs)
    span = (z1 - z0) or 1.0

    spine_tgt = sorted([b for b in bones if classify(b.name) == ("spine", "")],
                       key=lambda b: b.head_local.z)
    limb_tgt = {}
    for b in bones:
        fam, side = classify(b.name)
        if fam in FAMILY_ALIAS:
            limb_tgt.setdefault((fam, side), []).append(b)

    src_spine = [n for n in src_bones if classify(n) == ("spine", "")]
    # 源脊柱按解剖序 + 同名数字后缀排（Spine01 < Spine02；纯命名序会并列导致顺序不稳）
    order_hint = ["root", "hip", "pelvis", "waist", "spine", "chest", "neck", "head"]

    def src_key(n):
        low = n.lower()
        rank = next((i for i, k in enumerate(order_hint) if k in low), len(order_hint))
        num = re.search(r"(\d+)$", low)
        return (rank, int(num.group(1)) if num else 0)

    # 有完整 rest 骨架高度时优先按静止姿态高度排序（与目标同口径）；
    # 旧 clip 只有稀疏 bones 时退回命名序。绝不能用「哪些骨刚好在动」推解剖排名。
    if src_z:
        src_spine.sort(key=lambda n: (float(src_z.get(n, 0.0)), src_key(n)))
    else:
        src_spine.sort(key=src_key)

    mapping, notes = {}, []
    for i, sn in enumerate(src_spine):
        if not spine_tgt:
            continue
        j = round(i * (len(spine_tgt) - 1) / max(1, len(src_spine) - 1))
        mapping[sn] = spine_tgt[j].name
        notes.append(f"spine {sn:14s} → {spine_tgt[j].name}  (rank {i}/{len(src_spine)-1} → {j}/{len(spine_tgt)-1})")

    for sn in src_bones:
        fam, side = classify(sn)
        if fam not in FAMILY_ALIAS:
            continue
        cands = limb_tgt.get((fam, side), [])
        if not cands:
            notes.append(f"MISS  {sn:14s} 目标无 {fam}/{side or '中线'}")
            continue
        cands.sort(key=lambda b: len(b.name))
        mapping[sn] = cands[0].name
        notes.append(f"limb  {sn:14s} → {cands[0].name}")

    # 碰撞：多源 → 同一目标，标记出来由应用阶段复合
    rev = {}
    for s, t in mapping.items():
        rev.setdefault(t, []).append(s)
    for t, ss in rev.items():
        if len(ss) > 1:
            notes.append(f"COLLIDE {t} ← {ss}（旋转相乘复合）")
    return mapping, notes


def main():
    a = argv()
    clip = read_json(a["clip"])
    arm = pick_armature(a["arm"])
    print(f"TGT {arm.name}  bones={len(arm.data.bones)}  clip={clip['clip']}  frames={clip['frames']}")

    rest_meta = clip.get("rest_bones")
    if rest_meta:
        src_names = [b["name"] if isinstance(b, dict) else str(b) for b in rest_meta]
        src_z = {b["name"]: float(b["head"][2]) for b in rest_meta
                 if isinstance(b, dict) and b.get("name") and len(b.get("head") or []) >= 3}
    else:
        src_names = list(clip["bones"])
        src_z = None
    mapping, notes = build_map(src_names, arm, src_z=src_z)
    for n in notes:
        print("  " + n)
    assert mapping, "没有一条骨映射成功"

    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    if arm.animation_data is None:
        arm.animation_data_create()
    for t in arm.animation_data.nla_tracks:
        t.mute = True
    arm.animation_data.action = None

    name = f"{clip['clip']}_{a['suffix']}"
    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    arm.animation_data.action = act           # 115 坑 1：先挂架再插键

    n = clip["frames"]
    for f in range(1, n + 1):
        acc: dict[str, Quaternion] = {}
        for sn, tname in mapping.items():
            frames = clip["bones"].get(sn)
            if not frames:
                continue
            if len(frames) < n:
                raise ValueError("clip bone %s 只有 %d 帧，少于 frames=%d" % (sn, len(frames), n))
            w, x, y, z = frames[f - 1]
            d = Quaternion((w, x, y, z))
            acc[tname] = acc[tname] @ d if tname in acc else d
        for tname, d in acc.items():
            tpb = arm.pose.bones.get(tname)
            if tpb is None:
                continue
            # clip 存的是源骨相对自身 rest 的局部旋转增量（identity 即零旋转）。
            # Blender pose_bone.rotation_quaternion 就在该骨局部 rest 坐标系里，直接赋值；
            # 旧实现再乘目标 rest 朝向 rt，会把 identity 也转成 rt（X 向骨 90°）并整体错轴。
            tpb.rotation_quaternion = d
            tpb.keyframe_insert("rotation_quaternion", frame=f)

    arm.animation_data.action = None
    for t in arm.animation_data.nla_tracks:
        t.mute = False
    a["out"].parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(a["out"]))
    print(f"SAVED {a['out']}  action={name}  frames=1..{n}  mapped={len(mapping)}")


if __name__ == "__main__":
    main()
