# -*- coding: utf-8 -*-
"""rig_name_map.py — 骨名族 → 交付标准槽位（VRM 1.0 / Unity Humanoid）

只做名字映射，不改骨。三个用途：
  1) 交付前自检：交付 GLB 能否填满 Unity Humanoid 必填槽（fatal 缺失直接报）；
  2) 导出/重命名：把家族名翻成 VRM1 camelCase，供 UniVRM / VRChat 工程直接读；
  3) 文档口径：同一张表说清 Tripo/Rigify/Mixamo/VRM0/MMD 的对应关系。

    python _rigcheck/rig_name_map.py --glb x.glb [--json out.json]

必填槽（Unity Humanoid）：hips, spine, head, 双侧 upperArm/lowerArm/hand、upperLeg/lowerLeg/foot。
可选槽：chest, upperChest, neck, shoulder, toes, eyes, jaw。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, json, re, argparse
import os as _os, sys as _sys  # noqa: E402
from rigcheck_util import write_json  # noqa: E402

CANON = {   # 各族"标准名"，优先于家族正则：改名半途时旧名不得抢槽
 "hips": ["hips", "Hips", "下半身", "センター"], "spine": ["spine", "Spine", "上半身"],
 "chest": ["chest", "Chest", "上半身2"], "upperChest": ["upperChest", "UpperChest"],
 "neck": ["neck", "Neck", "首"], "head": ["head", "Head", "頭"],
 "leftUpperArm": ["leftUpperArm", "左腕"], "leftLowerArm": ["leftLowerArm", "左ひじ"],
 "leftHand": ["leftHand", "左手首"], "rightUpperArm": ["rightUpperArm", "右腕"],
 "rightLowerArm": ["rightLowerArm", "右ひじ"], "rightHand": ["rightHand", "右手首"],
 "leftUpperLeg": ["leftUpperLeg", "左足"], "leftLowerLeg": ["leftLowerLeg", "左ひざ"],
 "leftFoot": ["leftFoot", "左足首"], "leftToes": ["leftToes", "左つま先"],
 "rightUpperLeg": ["rightUpperLeg", "右足"], "rightLowerLeg": ["rightLowerLeg", "右ひざ"],
 "rightFoot": ["rightFoot", "右足首"], "rightToes": ["rightToes", "右つま先"],
 "leftShoulder": ["leftShoulder", "左肩"], "rightShoulder": ["rightShoulder", "右肩"],
}

REQUIRED = ["hips", "spine", "head",
            "leftUpperArm", "leftLowerArm", "leftHand",
            "rightUpperArm", "rightLowerArm", "rightHand",
            "leftUpperLeg", "leftLowerLeg", "leftFoot",
            "rightUpperLeg", "rightLowerLeg", "rightFoot"]
OPTIONAL = ["chest", "upperChest", "neck", "leftShoulder", "rightShoulder",
            "leftToes", "rightToes"]

# 每个槽位按家族优先级给候选正则；族名会同时覆盖 Tripo(DEF-)、Rigify、Mixamo、VRM0、VRM1、Unity generic、MMD 日文
SLOTS = {
 "hips": [r"^DEF-spine$", r"^DEF-hips$", r"^hips$", r"^Hips$", r"^mixamorig:Hips$", r"^J_Bip_C_Hips$", r"センター", r"下半身"],
 "spine": [r"^DEF-spine\.003$", r"^DEF-spine\.002$", r"^DEF-spine\.001$", r"^spine$", r"^Spine$", r"^mixamorig:Spine$", r"^J_Bip_C_Spine$", r"上半身"],
 "chest": [r"^DEF-spine\.004$", r"^chest$", r"^Chest$", r"^mixamorig:Spine1$", r"^J_Bip_C_Chest$", r"上半身2"],
 "upperChest": [r"^DEF-spine\.005$", r"^upperChest$", r"^UpperChest$", r"^mixamorig:Spine2$", r"^J_Bip_C_UpperChest$"],
 "neck": [r"^DEF-neck$", r"^neck$", r"^Neck$", r"^mixamorig:Neck$", r"^J_Bip_C_Neck$", r"首"],
 "head": [r"^DEF-head$", r"^DEF-spine\.006$", r"^head$", r"^Head$", r"^mixamorig:Head$", r"^J_Bip_C_Head$", r"頭"],
 "leftShoulder": [r"^DEF-shoulder\.L$", r"^shoulder\.L$", r"^mixamorig:LeftShoulder$", r"^J_Bip_L_Shoulder$", r"^leftShoulder$", r"左肩"],
 "rightShoulder": [r"^DEF-shoulder\.R$", r"^shoulder\.R$", r"^mixamorig:RightShoulder$", r"^J_Bip_R_Shoulder$", r"^rightShoulder$", r"右肩"],
 "leftUpperArm": [r"^DEF-upper_arm\.L$", r"^upper_arm\.L$", r"^mixamorig:LeftArm$", r"^J_Bip_L_UpperArm$", r"^leftUpperArm$", r"左腕"],
 "leftLowerArm": [r"^DEF-forearm\.L$", r"^forearm\.L$", r"^mixamorig:LeftForeArm$", r"^J_Bip_L_LowerArm$", r"^leftLowerArm$", r"左ひじ"],
 "leftHand": [r"^DEF-hand\.L$", r"^hand\.L$", r"^mixamorig:LeftHand$", r"^J_Bip_L_Hand$", r"^leftHand$", r"左手首"],
 "rightUpperArm": [r"^DEF-upper_arm\.R$", r"^upper_arm\.R$", r"^mixamorig:RightArm$", r"^J_Bip_R_UpperArm$", r"^rightUpperArm$", r"右腕"],
 "rightLowerArm": [r"^DEF-forearm\.R$", r"^forearm\.R$", r"^mixamorig:RightForeArm$", r"^J_Bip_R_LowerArm$", r"^rightLowerArm$", r"右ひじ"],
 "rightHand": [r"^DEF-hand\.R$", r"^hand\.R$", r"^mixamorig:RightHand$", r"^J_Bip_R_Hand$", r"^rightHand$", r"右手首"],
 "leftUpperLeg": [r"^DEF-thigh\.L$", r"^thigh\.L$", r"^mixamorig:LeftUpLeg$", r"^J_Bip_L_UpperLeg$", r"^leftUpperLeg$", r"左足"],
 "leftLowerLeg": [r"^DEF-shin\.L$", r"^shin\.L$", r"^mixamorig:LeftLeg$", r"^J_Bip_L_LowerLeg$", r"^leftLowerLeg$", r"左ひざ"],
 "leftFoot": [r"^DEF-foot\.L$", r"^foot\.L$", r"^mixamorig:LeftFoot$", r"^J_Bip_L_Foot$", r"^leftFoot$", r"左足首"],
 "rightUpperLeg": [r"^DEF-thigh\.R$", r"^thigh\.R$", r"^mixamorig:RightUpLeg$", r"^J_Bip_R_UpperLeg$", r"^rightUpperLeg$", r"右足"],
 "rightLowerLeg": [r"^DEF-shin\.R$", r"^shin\.R$", r"^mixamorig:RightLeg$", r"^J_Bip_R_LowerLeg$", r"^rightLowerLeg$", r"右ひざ"],
 "rightFoot": [r"^DEF-foot\.R$", r"^foot\.R$", r"^mixamorig:RightFoot$", r"^J_Bip_R_Foot$", r"^rightFoot$", r"右足首"],
}


def map_names(names, warn=None):
    """槽位名优先：先认标准裸名（hips / leftUpperLeg / 下半身），再走家族正则。

    改名半途的资产会同时留着 `spine` 和 `DEF-spine.003`，此时必须让标准名赢，
    否则旧名会把槽抢走（实测踩过）。warn 传入 dict 可收集多命中冲突。
    """
    out = {}
    for slot, pats in SLOTS.items():
        cand = CANON.get(slot, [slot, slot[0].upper() + slot[1:]])
        std = [n for n in names if n in cand]
        if std:
            out[slot] = std[0]; continue
        hits = []
        for pat in pats:
            h = next((n for n in names if re.fullmatch(pat, n)), None)
            if h and h not in hits:
                hits.append(h)
        if hits:
            out[slot] = hits[0]
            if warn is not None and len(hits) > 1:
                warn[slot] = hits
    return out


def coverage(m):
    miss = [s for s in REQUIRED if s not in m]
    return len(REQUIRED) - len(miss), miss


def glb_joints(path):
    import struct
    data = open(path, "rb").read(); off = 12
    while off < len(data):
        clen, ctype = struct.unpack_from("<II", data, off); off += 8
        chunk = data[off:off + clen]; off += clen
        if ctype == 0x4E4F534A:
            j = json.loads(chunk.decode("utf-8")); break
    names = [n.get("name", "") for n in j.get("nodes", [])]
    joints = []
    for s in j.get("skins", []):
        joints += [names[i] for i in s.get("joints", []) if i < len(names)]
    return joints or names


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glb", required=True); ap.add_argument("--json", default="")
    a = ap.parse_args()
    names = glb_joints(a.glb)
    m = map_names(names)
    n, miss = coverage(m)
    print("COVER %d/%d  missing=%s" % (n, len(REQUIRED), ",".join(miss) or "-"))
    for slot in REQUIRED + OPTIONAL:
        if slot in m: print("  %-14s <- %s" % (slot, m[slot]))
    if a.json: write_json(a.json, {"glb": a.glb, "coverage": n, "missing": miss, "map": m})


if __name__ == "__main__":
    main()
