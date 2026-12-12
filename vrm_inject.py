# -*- coding: utf-8 -*-
"""vrm_inject.py — 给已导出的 rigged GLB 注入 VRM 1.0 `VRMC_vrm` 扩展（骨名语义映射）。

ADR-001 定调（2026-12-02）：S6 垂直样板走 VRM 1.0，深度=中（骨名映射 + 基础 morph）。
本工具做「骨名映射」这一半：**只改 GLB 的 JSON 块，加 `extensions.VRMC_vrm.humanoid`，
不动几何 / 骨架层级 / 权重 / 动画**。因此重跑 `glb_probe.py --poses` 数字应与注入前逐毫一致
（`002` §十 第 1 条验收口径：改名不改权重）。

为什么不改 DEF-* 骨名、也不重挂节点树：
- 改 DEF-* 名 → 破坏 `export_def_bones` 的 DEF- 前缀识别与探针关键词（`upper_arm`→`upperArm` 探针认不出）。
- 重挂腿到 hips 下 → 转 DEF-spine 会连带腿动，形变数字当场变，违背「映射不改权重」。
- VRM 的 `humanBones` 本就是「语义名 → glTF 节点索引」的解耦映射，retarget 按语义角色走，
  不要求严格树父子（实测本仓 Rigify 交付件腿/臂都平铺在 armature 根下，见 docs/727）。

规范核对（2026-12-02，vrm-c/vrm-specification VRMC_vrm-1.0）：
- 扩展名 `VRMC_vrm`（**不是** `VRMC_humanoid`——docs/002 §十 旧写法有误，本工具按 spec 落地）。
- 结构 `extensions.VRMC_vrm.humanoid.humanBones.<语义名> = {"node": <glTF节点索引>}`。
- **15 必需骨**：hips / spine / head + 每侧 (upperArm / lowerArm / hand / upperLeg / lowerLeg / foot)。
  chest / upperChest / neck / toes / shoulder / 手指 / twist 在 1.0 均为**可选**（0.x 里 chest/neck 必需）。
- `meta` 段必需（name 等）。本工具写最小合法 meta，作者信息走命令行。

用法（无头，纯 Python，不开 Blender）：
    python _rigcheck/vrm_inject.py <in.glb> --out <vrm.glb> --name 莲 [--author X] [--verbose]
退出码：0 = 注入成功且 15 必需骨全覆盖；1 = 必需骨缺失（列出缺哪些，不写文件）；2 = 输入/解析错。
"""
from __future__ import annotations
import argparse
import json
import struct
import sys
from pathlib import Path
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import read_json  # noqa: E402

# Rigify DEF-* 骨名 → VRM 1.0 humanoid 语义名。
# 键 = VRM 语义名，值 = DEF 骨名（不含 DEF- 前缀，匹配时自动补）。
# 依据本仓莲（Rigify human metarig）实测骨清单（docs/727）。
# 脊柱按高度分档：spine(0.548)=hips → spine.006(0.851)=head。
#
# **关键约束**：VRM 1.0 `humanBones` 是严格的 55 名字 enum（`additionalProperties: false`），
# 非法 key 会被 UniVRM 校验拒绝。`*Twist` 骨（ThighTwist/CalfTwist/ArmTwist/ForearmTwist）
# **不在 1.0 enum 里**（0.x 有但 1.0 废除，Unity HumanBodyBones 也无 twist 槽位）。
# Twist 骨在 VRM 1.0 走 `VRMC_node_constraint` 扩展，不进 humanoid 映射。
RIGIFY_TO_VRM = {
    # 躯干（1.0 必需：hips/spine/head/neck；chest/upperChest 可选）
    "hips":        "spine",
    "spine":       "spine.001",
    "chest":       "spine.002",
    "upperChest":  "spine.003",
    "neck":        "spine.004",
    "head":        "spine.005",   # 005 是真实头骨段（实测长 0.047），006 只有 0.026 是头顶末端
    # 腿（必需 6 根：upperLeg/lowerLeg/foot ×2；toes 可选；thighTwist/calfTwist 不在 1.0 enum）
    "leftUpperLeg":     "thigh.L",
    "leftLowerLeg":     "shin.L",
    "leftFoot":         "foot.L",
    "leftToes":         "toe.L",
    "rightUpperLeg":    "thigh.R",
    "rightLowerLeg":    "shin.R",
    "rightFoot":        "foot.R",
    "rightToes":        "toe.R",
    # 臂（必需 6 根：upperArm/lowerArm/hand ×2；shoulder 可选；armTwist/forearmTwist 不在 1.0 enum）
    "leftShoulder":     "shoulder.L",
    "leftUpperArm":     "upper_arm.L",
    "leftLowerArm":     "forearm.L",
    "leftHand":         "hand.L",
    "rightShoulder":    "shoulder.R",
    "rightUpperArm":    "upper_arm.R",
    "rightLowerArm":    "forearm.R",
    "rightHand":        "hand.R",
}

# 交付件的骨名族不止 Rigify：实测 2026-12-10「常陆茉子-制服-绑定-v2.glb」是 mixamorig: 系
# （mixamorig:Hips / Spine / LeftUpLeg / LeftArm / LeftFoot …，另带 8 根 SkirtB*），
# 原实现只试 "DEF-" + 骨名 → 当场「必需骨缺失 15/15」，一件交付件都过不了（ADR-010 已定 .vrm 是交付腿）。
# **不能**拿 Rigify 的 def_suffix 反推 mixamo 名：Rigify 的 hips 落在 DEF-spine（第一根脊柱骨），
# 而 mixamo 的骨盆叫 mixamorig:Hips——语义错一层，hips 会被错绑到 Spine 上。所以按 VRM 语义名单独列。
_MIXAMO = {
    "hips": "Hips", "spine": "Spine", "chest": "Spine1", "upperChest": "Spine2",
    "neck": "Neck", "head": "Head",
    "leftShoulder": "LeftShoulder", "leftUpperArm": "LeftArm",
    "leftLowerArm": "LeftForeArm", "leftHand": "LeftHand",
    "rightShoulder": "RightShoulder", "rightUpperArm": "RightArm",
    "rightLowerArm": "RightForeArm", "rightHand": "RightHand",
    "leftUpperLeg": "LeftUpLeg", "leftLowerLeg": "LeftLeg",
    "leftFoot": "LeftFoot", "leftToes": "LeftToeBase",
    "rightUpperLeg": "RightUpLeg", "rightLowerLeg": "RightLeg",
    "rightFoot": "RightFoot", "rightToes": "RightToeBase",
}


def _node_candidates(vrm_name: str, def_suffix: str):
    """同一根骨在交付件里可能的节点名：Rigify（DEF-/裸名）与 mixamo 前缀（按 VRM 语义名取）。"""
    out = ["DEF-" + def_suffix, def_suffix]
    if vrm_name in _MIXAMO:
        out.append("mixamorig:" + _MIXAMO[vrm_name])
    return out


# 手指（可选，但出现必须按父子链完整）：VRM 用 Thumb/Index/Middle/Ring/Little，Rigify 用 thumb/f_index/...
_FINGER_MAP = {
    "Thumb":   ("thumb", ["Metacarpal", "Proximal", "Distal"]),   # thumb.01=Metacarpal(0.x 叫 Proximal)
    "Index":   ("f_index",  ["Proximal", "Intermediate", "Distal"]),
    "Middle":  ("f_middle", ["Proximal", "Intermediate", "Distal"]),
    "Ring":    ("f_ring",   ["Proximal", "Intermediate", "Distal"]),
    "Little":  ("f_pinky",  ["Proximal", "Intermediate", "Distal"]),
}
for _side in ("left", "right"):
    for _vrm_f, (_def_f, _segs) in _FINGER_MAP.items():
        for _i, _seg in enumerate(_segs, start=1):
            RIGIFY_TO_VRM[f"{_side}{_vrm_f}{_seg}"] = f"{_def_f}.{_i:02d}.{_side[0].upper()}"

# VRM 1.0 的 15 根必需骨（spec 权威；缺任一 = 不是合法 VRM humanoid）
REQUIRED_BONES = [
    "hips", "spine", "head",
    "leftUpperLeg", "leftLowerLeg", "leftFoot",
    "rightUpperLeg", "rightLowerLeg", "rightFoot",
    "leftUpperArm", "leftLowerArm", "leftHand",
    "rightUpperArm", "rightLowerArm", "rightHand",
]


def _read_glb(path: Path):
    raw = path.read_bytes()
    if raw[:4] != b"glTF" or len(raw) < 20:
        raise ValueError(f"不是 GLB（缺 glTF 魔数）：{path}")
    ver, total = struct.unpack("<II", raw[8:16])
    off = 12
    json_chunk = None
    bin_chunk = None
    bin_off = None
    while off + 8 <= len(raw):
        clen, ctype = struct.unpack("<II", raw[off:off + 8])
        cdata = raw[off + 8: off + 8 + clen]
        if ctype == 0x4E4F534A:      # 'JSON'
            json_chunk = cdata
        elif ctype == 0x004E4942:    # 'BIN'
            bin_chunk = cdata
            bin_off = off + 8
        off += 8 + clen
    if json_chunk is None:
        raise ValueError(f"GLB 无 JSON 块：{path}")
    return json.loads(json_chunk.decode("utf-8")), bin_chunk, ver


def _write_glb(path: Path, gltf: dict, bin_chunk):
    jb = json.dumps(gltf, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    # JSON 块必须 4 字节对齐（空格填充）
    jb += b" " * ((4 - len(jb) % 4) % 4)
    body = struct.pack("<II", len(jb), 0x4E4F534A) + jb
    if bin_chunk:
        bc = bin_chunk + b"\x00" * ((4 - len(bin_chunk) % 4) % 4)
        body += struct.pack("<II", len(bc), 0x004E4942) + bc
    blob = b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body
    path.write_bytes(blob)


def _bone_roots(gltf: dict):
    """骨架根骨：skin.joints 里父节点不是另一根 joint 的那些。

    为什么要卡这一条（2026-12-10 实测）：VRM/Unity Humanoid 要求整个人形是**一棵树**、
    hips 是全体骨的祖先，引擎靠这条层级去对齐 bind pose。Tripo 直出的 DEF 系交付件
    在 glb 里就是 11 棵树（thigh/pelvis/breast/shoulder/upper_arm/spine 各自挂 armature 下），
    骨名 15/15 全中、VRM 扩展照样写得进去，但 Unity 侧 Avatar 配置会失败或错位。
    只查骨名存在 = 假绿灯，必须在写文件前把树形卡住。
    """
    skins = gltf.get("skins") or []
    if not skins:
        return []
    joints = set(skins[0].get("joints", []))
    parent = {}
    for i, n in enumerate(gltf.get("nodes", [])):
        for c in n.get("children", []):
            parent[c] = i
    return [j for j in joints if parent.get(j) not in joints]


_CT = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5125: ("I", 4), 5126: ("f", 4)}
_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _acc_rows(gltf, bin_chunk, idx):
    """把 accessor 读成行列表（只支持本项目会遇到的紧凑布局）。"""
    a = gltf["accessors"][idx]
    n = a["count"]
    comp = _NCOMP[a["type"]]
    fmt, size = _CT[a["componentType"]]
    bv = gltf["bufferViews"][a["bufferView"]]
    base = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride") or comp * size
    out = []
    for i in range(n):
        off = base + i * stride
        out.append(struct.unpack_from("<" + fmt * comp, bin_chunk, off))
    return out, a.get("normalized", False), a["componentType"]


def _dominant_counts(gltf, bin_chunk):
    """每个 joint 节点「支配」多少顶点（最大权重落点）。

    为什么要有这一列（2026-12-10 Koharu 实测）：refit 骨架里有 `DEF-forearm.L` 与
    `DEF-forearm.L.001` 这种**重名孪生骨**，权重全在 `.001` 上；`humanoid` 按名字映射
    会落到空的那根——15/15 必需骨命中、VRM 结构完全合法，可动画一转手臂网格不动。
    名字命中≠承重命中，故在写文件前按权重反查一次。
    """
    counts = {}
    if not bin_chunk:
        return counts
    skins = gltf.get("skins") or []
    skin_joints = skins[0].get("joints", []) if skins else []   # JOINTS_0 是 joints 下标，不是节点号
    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            at = prim.get("attributes") or {}
            if "JOINTS_0" not in at or "WEIGHTS_0" not in at:
                continue
            jrows, _, _ = _acc_rows(gltf, bin_chunk, at["JOINTS_0"])
            weights, norm, ct = _acc_rows(gltf, bin_chunk, at["WEIGHTS_0"])
            scale = 1.0
            if norm:
                scale = 1.0 / (255.0 if ct == 5121 else 65535.0)
            for js, ws in zip(jrows, weights):
                best, bw = -1, 0.0
                for j, w in zip(js, ws):
                    w = w * scale
                    if w > bw:
                        bw, best = w, j
                if best >= 0 and bw > 0:
                    node = skin_joints[best] if best < len(skin_joints) else best
                    counts[node] = counts.get(node, 0) + 1
    return counts


def _base_name(nm):
    """去掉 `.001` / `.002`（glb 里常被写成 `001`）这类 Blender 重名后缀，用于找孪生骨。"""
    import re as _re
    return _re.sub(r"\.?\d{3}$", "", nm or "")


def _subtree(gltf, idx):
    """节点 idx 及其全部后代（骨链串联的判定基础）。"""
    nodes = gltf.get("nodes", [])
    seen, stack = set(), [idx]
    while stack:
        i = stack.pop()
        if i in seen:
            continue
        seen.add(i)
        stack.extend(nodes[i].get("children", []))
    return seen


def _subtree_weight(gltf, idx, counts):
    """该骨**及其后代**的支配顶点总数。

    2026-12-10 更正：`DEF-forearm.L.001` 不是副本，是 `DEF-forearm.L` 的**续段子骨**（父链互现）。
    转动 `DEF-forearm.L` 时子骨一起转，权重落在子骨上照样动——所以判据不是「该骨自己承重」，
    而是「**子树**里有没有权重」。上一版按"自己 0 就 remap"会把 semantic 挂到子段上，属错修。
    """
    return sum(counts.get(i, 0) for i in _subtree(gltf, idx))


def _sibling_dupes(gltf, idx, counts):
    """同父、同基名、且自己承重的兄弟骨——这才是真副本（Blender 拷出来的平行骨）。"""
    nodes = gltf.get("nodes", [])
    par = None
    for i, n in enumerate(nodes):
        if idx in n.get("children", []):
            par = i
            break
    if par is None:
        return []
    base = _base_name(nodes[idx].get("name", ""))
    out = []
    for c in nodes[par].get("children", []):
        if c == idx:
            continue
        nm = nodes[c].get("name", "")
        if _base_name(nm) == base and counts.get(c, 0) > 0:
            out.append(c)
    return out


def _remap_to_weighted(gltf, human, counts, verbose=True):
    """humanoid 槽位的承重体检：子树承重 / 真副本改挂 / 真空骨。

    三态：
      · OK        —— 子树（含续段子骨）有承重：旋转会传下去，合法
      · DETACHED  —— 自己子树 0 承重，但同父同基名的**平行副本**有：改挂副本并报 REMAP
      · EMPTY     —— 子树 0 承重（真没有权重，如无指骨的资产）
    """
    nodes = gltf.get("nodes", [])
    remapped, empty = [], []
    for sem, slot in human.items():
        idx = slot["node"]
        if _subtree_weight(gltf, idx, counts) > 0:
            continue
        dup = _sibling_dupes(gltf, idx, counts)
        if dup:
            best = max(dup, key=lambda i: counts[i])
            remapped.append((sem, nodes[idx].get("name"), nodes[best].get("name"), counts[best]))
            slot["node"] = best
        else:
            empty.append((sem, nodes[idx].get("name", "")))
    if verbose:
        for sem, old, new, c in remapped:
            print(f"VRM HUMANOID-REMAP {sem}: {old}(子树 0 承重) -> 平行副本 {new}({c})")
        for sem, nm in empty:
            print(f"VRM HUMANOID-EMPTY {sem}: {nm} 子树 0 支配顶点（转这根骨，网格不动）")
    return remapped, empty


def build_human_bones(gltf: dict, verbose=False, name_map=None):
    """返回 (humanBones dict, 已映射语义名集合, 缺失必需骨列表)。

    `name_map`（VRM 语义 → 该资产的骨名）优先于 DEF- 约定：PMX 直出的资产骨名是
    `上半身`/`左ひじ` 这类 MMD 标准名，靠 `tags/mmd_vrm_map.json` 才进得了 humanoid。
    """
    nodes = gltf.get("nodes", [])
    name2idx = {}
    for i, n in enumerate(nodes):
        nm = n.get("name")
        if nm:
            name2idx[nm] = i
    human = {}
    mapped = set()
    missing_required = []
    name_map = name_map or {}
    for vrm_name, def_suffix in RIGIFY_TO_VRM.items():
        cands = list(_node_candidates(vrm_name, def_suffix))
        if vrm_name in name_map:
            cands = [name_map[vrm_name]] + cands
        idx = next((name2idx[c] for c in cands if c in name2idx), None)
        if idx is None:
            if vrm_name in REQUIRED_BONES:
                missing_required.append(vrm_name)
            continue
        human[vrm_name] = {"node": idx}
        mapped.add(vrm_name)
    if verbose:
        print(f"节点总数={len(nodes)}  已映射 VRM 骨={len(mapped)}  "
              f"必需骨命中={len([b for b in REQUIRED_BONES if b in mapped])}/15")
        unmapped_nodes = [n for n in name2idx if n.startswith("DEF-")
                          and n[4:] not in set(RIGIFY_TO_VRM.values())]
        if unmapped_nodes:
            print("未映射的 DEF 骨（VRM 无对应槽位，留作中间件）：",
                  ", ".join(sorted(unmapped_nodes)))
    return human, mapped, missing_required


def build_spring_bone(gltf, skirt_prefix="DEF-skirt.", stiffness=0.5, drag=0.6,
                      gravity=1.0, hit=0.03):
    """自动建 VRMC_springBone：`<prefix><NNN>` 每根一串（含 `_s1/_s2` 子段），左右腿 capsule 当碰撞体。

    规范（VRMC_springBone-1.0）：`springs[i].joints[n]` 必须是 `joints[n+1]` 的祖先；平行骨
    不能共用一条链，所以每条扇骨各自一条链。collider 的 `node` + 局部 `offset/tail` 组成
    capsule，`tail` 取子骨（shin）相对父骨（thigh）的 translation（glTF Y-up 空间）。
    """
    nodes = gltf.get("nodes", [])
    idx = {n.get("name"): i for i, n in enumerate(nodes) if n.get("name")}
    chains = []
    for i in range(64):
        root = f"{skirt_prefix}{i:03d}"
        if root not in idx:
            break
        ch = [root] + [f"{root}_s{k}" for k in (1, 2) if f"{root}_s{k}" in idx]
        chains.append(ch)
    if not chains:
        return None, []
    colliders, groups = [], []
    for side in ("L", "R"):
        t, s = f"DEF-thigh.{side}", f"DEF-shin.{side}"
        if t not in idx or s not in idx:
            continue
        trans = [0, 0, 0]
        for c in nodes[idx[t]].get("children", []):
            if c == idx[s]:
                trans = nodes[idx[s]].get("translation", [0, 0, 0])
                break
        colliders.append({"node": idx[t],
                          "shape": {"capsule": {"offset": [0, 0, 0], "radius": 0.085,
                                                "tail": list(trans)}}})
        groups.append({"name": "leg" + side, "colliders": [len(colliders) - 1]})
    springs = []
    for ci, ch in enumerate(chains):
        joints = []
        for k, nm in enumerate(ch):
            joints.append({"node": idx[nm],
                           "stiffness": float(stiffness) * (1.0 if k == 0 else 1.4),
                           "gravityPower": float(gravity),
                           "gravityDir": [0, -1, 0],
                           "dragForce": float(drag),
                           "hitRadius": float(hit)})
        springs.append({"name": f"skirt{ci}", "joints": joints,
                        "colliderGroups": list(range(len(groups)))})
    return {"specVersion": "1.0", "colliders": colliders,
            "colliderGroups": groups, "springs": springs}, chains


def build_spring_bone_from_tags(gltf, tags_path):
    """按标签表建 spring（四十五轮）。标签命中 0 根或段长取不到 → 直接 SystemExit，不静默跳过。

    参数来源全部是结构量或登记值：
      hitRadius  = 0.45 × min(相邻段长)   （由节点 translation 算，不给经验常数）
      stiffness  / dragForce / gravityPower 取标签表；target_fps 必须一起登记（Verlet 依赖 delta）。
      colliderGroups 先建双腿 capsule（与旧实现同参），标签按名字引用。
    """
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from bone import bone_tags

    data = bone_tags.load(tags_path)
    built = bone_tags.built_tags(data, spring=True)
    if not built:
        raise SystemExit("EMPTY-MATCH 标签表里没有 status=built 且 spring=true 的链")
    nodes = gltf.get("nodes", [])
    idx = {n.get("name"): i for i, n in enumerate(nodes) if n.get("name")}
    colliders, groups = [], {}
    for side in ("L", "R"):
        t, sh = f"DEF-thigh.{side}", f"DEF-shin.{side}"
        if t not in idx or sh not in idx:
            continue
        trans = [0, 0, 0]
        for c in nodes[idx[t]].get("children", []):
            if c == idx[sh]:
                trans = nodes[idx[sh]].get("translation", [0, 0, 0])
                break
        colliders.append({"node": idx[t],
                          "shape": {"capsule": {"offset": [0, 0, 0], "radius": 0.085,
                                                "tail": list(trans)}}})
        groups["leg" + side] = {"name": "leg" + side, "colliders": [len(colliders) - 1]}
    springs, names = [], []
    for t in built:
        joints = t.get("joints") or []
        miss = [j for j in joints if j not in idx]
        if miss:
            raise SystemExit("EMPTY-MATCH %s：节点缺失 %s" % (t.get("tag"), miss[:4]))
        hit = bone_tags.seg_hit_radius(gltf, joints)
        if hit is None:
            raise SystemExit("EMPTY-MATCH %s：取不到相邻段长，hitRadius 无法派生" % t.get("tag"))
        jl = []
        for k, nm in enumerate(joints):
            jl.append({"node": idx[nm],
                       "stiffness": float(t.get("stiffness", 0.5)) * (1.0 if k == 0 else 1.4),
                       "gravityPower": float(t.get("gravityPower", 1.0)),
                       "gravityDir": [0, -1, 0],
                       "dragForce": float(t.get("dragForce", 0.6)),
                       "hitRadius": float(hit) * (1.0 if k == 0 else 0.85)})
        gi = [i for i, g in enumerate(groups.values())
              if g["name"] in (t.get("colliderGroups") or [])]
        if not gi:
            raise SystemExit("CHAIN-COLLIDERS %s：标签没有可用 colliderGroup" % t.get("tag"))
        springs.append({"name": t.get("tag"), "joints": jl, "colliderGroups": gi})
        names.append(t.get("tag"))
        print("spring[%s] joints=%d hitRadius=%.4f fps=%s" % (
            t.get("tag"), len(jl), hit, data.get("target_fps")))
    return ({"specVersion": "1.0", "colliders": colliders,
             "colliderGroups": list(groups.values()), "springs": springs}, names)


_LIMB_SEM = ("leftLowerArm", "rightLowerArm", "leftHand", "rightHand",
             "leftUpperArm", "rightUpperArm", "leftLowerLeg", "rightLowerLeg",
             "leftFoot", "rightFoot", "leftUpperLeg", "rightUpperLeg")


def inject(glb_in: Path, glb_out: Path, name: str, author: str, verbose=False,
           no_face_z=False, spring=False, spring_tags=None, allow_empty_humanoid=False,
           name_map=None):
    gltf, bin_chunk, ver = _read_glb(glb_in)
    human, mapped, missing = build_human_bones(gltf, verbose=verbose, name_map=name_map)
    # 名字命中≠承重命中：先按权重把 humanoid 拉到真正带权重的孪生骨上，再判空骨
    counts = _dominant_counts(gltf, bin_chunk)
    _remap_to_weighted(gltf, human, counts, verbose=True)
    empty_limb = [(sem, gltf["nodes"][h["node"]].get("name", ""))
                  for sem, h in human.items()
                  if sem in _LIMB_SEM and _subtree_weight(gltf, h["node"], counts) == 0]
    if empty_limb and not allow_empty_humanoid:
        print("VRM HUMANOID-EMPTY %d 根肢体骨 0 支配顶点（%s）——拒写；确属资产限制请加 "
              "--allow-empty-humanoid 并把它写进判词" % (len(empty_limb),
                                                         ", ".join("%s=%s" % x for x in empty_limb)),
              file=sys.stderr)
        raise SystemExit(4)
    if empty_limb:
        print("VRM HUMANOID-EMPTY-ALLOWED %s" % ", ".join("%s=%s" % x for x in empty_limb))
    if missing:
        print(f"必需骨缺失 {len(missing)}/15：{', '.join(missing)} —— 拒绝写文件", file=sys.stderr)
        return 1
    roots = _bone_roots(gltf)
    # Blender glTF 导出器会为多根/游离骨补一个 `neutral_bone` 容器。它不是骨架语义骨，
    # 不计入「骨架不是一棵树」判定（否则本次新增的 DEF-skirt 链会被误判拒绝落盘）。
    _nodes = gltf.get("nodes", [])
    _nm = (lambda r: str(_nodes[r].get("name", "")) if isinstance(r, int) else str(r))
    roots = [r for r in roots if _nm(r).lower() not in ("neutral_bone", "neutral")]
    if len(roots) > 1:
        nodes = gltf.get("nodes", [])
        nm = ", ".join(str(nodes[r].get("name", "?")) if isinstance(r, int) else str(r)
                       for r in roots[:8])
        print(f"骨架不是一棵树：{len(roots)} 个根骨（{nm}{' …' if len(roots) > 8 else ''}）"
              f"—— Humanoid 要求 hips 是全体祖先，拒绝写文件", file=sys.stderr)
        return 1
    # ── 朝向修正（2026-12-02 浏览器实渲发现，docs/737）──
    # VRM 1.0 约定模型面朝 +Z（three-vrm 默认机位在 +Z）；本仓 8/8 交付件按 docs/172
    # 拍板朝 −Z（VRM 0.x 口径）。不补 180° 根旋转 → 1.0 引擎默认机位看到后脑勺。
    # 修法 = 根节点（scene[0] 的 node）加 rotation=[0,1,0,0]（绕 Y 180°，刚性旋转
    # 不改任何边长/权重 → glb_probe 数字应逐毫不变，重导后必复核）。
    # three-vrm 的 `rotateVRM0()` 只对 metaVersion=="0" 生效，救不了 1.0 件。
    if not no_face_z:
        root_idx = gltf["scenes"][gltf.get("scene", 0)]["nodes"][0]
        root = gltf["nodes"][root_idx]
        old = root.get("rotation")
        if old and old != [0.0, 1.0, 0.0, 0.0]:
            print(f"警告：根节点 {root.get('name')} 已有 rotation {old}，叠加 180° 可能不对", file=sys.stderr)
        root["rotation"] = [0.0, 1.0, 0.0, 0.0]   # 绕 Y 轴 180°（四元数）
        if verbose:
            print(f"朝向修正：根节点 {root.get('name')} rotation=[0,1,0,0]（−Z → +Z，VRM 1.0 口径）")
    exts = gltf.setdefault("extensions", {})
    # meta 字段按 VRM 1.0 spec / three-vrm VRM1Meta：
    # 必需 name、authors[]、licenseUrl、metaVersion="1"；avatarPermission 小写驼峰枚举。
    exts["VRMC_vrm"] = {
        "specVersion": "1.0",
        "meta": {
            "name": name,
            "authors": [author],
            "metaVersion": "1",
            # VRM 1.0 正式许可地址。旧写法 `https://vrm.dev/en/vrm/license/` 是 0.x 时代的,
            # 严格引擎会**抛错拒载**（three-vrm 默认 acceptLicenseUrls 只收这个新地址,
            # 见 node_modules/@pixiv/three-vrm .../VRMMetaLoaderPlugin `_v1Import`）。
            # 2026-12-02 引擎实测（docs/731 §五 / .work/vrm_engine_test）坐实:JSON 自查过但引擎拒收。
            "licenseUrl": "https://vrm.dev/licenses/1.0/",
            "avatarPermission": "onlyAuthor",
            "allowExcessivelyViolentUsage": False,
            "allowExcessivelySexualUsage": False,
            "commercialUsage": "personalNonProfit",
        },
        "humanoid": {"humanBones": human},
    }
    used = gltf.setdefault("extensionsUsed", [])
    if "VRMC_vrm" not in used:
        used.append("VRMC_vrm")
    if spring_tags:
        sp, chains = build_spring_bone_from_tags(gltf, spring_tags)
        exts["VRMC_springBone"] = sp
        if "VRMC_springBone" not in used:
            used.append("VRMC_springBone")
        print(f"VRMC_springBone 注入（标签表）：{len(chains)} 条链 {chains}")
    elif spring:
        sp, chains = build_spring_bone(gltf)
        if sp:
            exts["VRMC_springBone"] = sp
            if "VRMC_springBone" not in used:
                used.append("VRMC_springBone")
            print(f"VRMC_springBone 注入：{len(chains)} 条链（{len(chains[0])} 段/链）"
                  f"× {len(sp['colliders'])} 个腿 capsule collider")
        else:
            print("警告：没找到 DEF-skirt.* 骨链，跳过 springBone", file=sys.stderr)
            spring = False
    # **不进 extensionsRequired**（2026-12-02 实测）：Blender 5.2 glTF 导入器对
    # Required 里的未知扩展硬拒（"Extension VRMC_vrm is not available"），
    # 本仓全部验收探针都经 Blender 导入 → 进 Required = 自断复核链。
    # 引擎侧按 Used + extensions 对象识别 VRM（three-vrm/UniVRM 均可读），不受影响。
    glb_out.parent.mkdir(parents=True, exist_ok=True)
    _write_glb(glb_out, gltf, bin_chunk)
    print(f"VRMC_vrm 注入完成：{len(mapped)} 根 VRM 骨 → {glb_out}")
    print(f"15 必需骨全覆盖 ✓")
    return 0


def _load_name_map(path):
    if not path:
        return None
    d = read_json(path)
    return d.get("map") or d


def main():
    ap = argparse.ArgumentParser(description="给 rigged GLB 注入 VRM 1.0 VRMC_vrm 扩展")
    ap.add_argument("glb", help="输入 GLB（已含 DEF-* 骨架）")
    ap.add_argument("--out", required=True, help="输出 VRM-ready GLB")
    ap.add_argument("--name", default="", help="VRM meta.name（资产名）")
    ap.add_argument("--author", default="assets-3d-model", help="VRM meta.author")
    ap.add_argument("--spring-tags", default=None,
                    help="按标签表建 spring（四十五轮）：只生成 status=built 的链，缺节点/段长即 SystemExit")
    ap.add_argument("--name-map", default=None,
                    help="资产骨名表（VRM 语义 → 骨名 JSON，见 tags/mmd_vrm_map.json）；PMX 直出必传")
    ap.add_argument("--allow-empty-humanoid", action="store_true",
                    help="允许肢体 humanoid 骨 0 支配顶点（资产本身缺指骨/权重时），"
                         "放过也要留 HUMANOID-EMPTY-ALLOWED 判词")
    ap.add_argument("--spring", action="store_true",
                    help="额外注入 VRMC_springBone（DEF-skirt.* 骨链 + 双腿 capsule collider）")
    ap.add_argument("--no-face-z", action="store_true",
                    help="不加 180° 根旋转（默认加：本仓交付件朝 −Z，VRM 1.0 约定 +Z）")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    src = Path(a.glb)
    if not src.exists():
        print(f"输入不存在：{src}", file=sys.stderr)
        return 2
    try:
        return inject(src, Path(a.out), a.name or src.stem, a.author,
                      verbose=a.verbose, no_face_z=a.no_face_z, spring=a.spring,
                      spring_tags=a.spring_tags,
                      allow_empty_humanoid=a.allow_empty_humanoid,
                      name_map=_load_name_map(a.name_map))
    except Exception as e:
        print(f"错误：{e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from rigcheck_util import ensure_utf8_stdio; ensure_utf8_stdio()   # GBK 控制台下 ✓⚠→ 抛 UnicodeEncodeError（toollint stdio-guard）
    sys.exit(main())
