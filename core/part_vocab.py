# -*- coding: utf-8 -*-
"""件语义词表：role 名集合、role→类、stem→role（纯 stdlib，单一真源）

为什么住在 core 而不是 part/：这张表被两个方向都要用——
  - `core/partclass.py`（闸门分类：决定用哪条阈值）在 core；
  - `tools/part/part_roles.py`（角色推断与权重白名单）在 part/。
core 不能反向 import part/，所以词表下沉到 core，两边都从它取，
免得同一件在「分类」与「白名单」里被判成不同东西（ADR §十八）。

三张表的关系：
  ROLES        13 个 role 名（机器 role 名的全集）
  ROLE_CLASS   role → 形变桶（skin/hair/cloth/control）——闸门按类取阈值
  STEM_TO_ROLE 件名 stem → role（拆分工具发出的件名与 role 的桥）
"""
from __future__ import annotations

CLASSES = ("skin", "hair", "cloth", "control")

ROLES = (
    "skin_shell", "skin_head", "hair",
    "cloth_upper", "cloth_coat", "cloth_skirt",
    "accessory_waist", "accessory_sleeve", "shoe",
    "skin_arm", "skin_leg", "control", "unknown",
)

# role → 形变桶。`unknown` 落 cloth：与旧名表「其余一律 cloth」一致，
# 另立一个 unknown 桶会让按类取阈值的代码多一档而没有对应阈值。
ROLE_CLASS = {
    "skin_shell": "skin",
    "skin_head": "skin",
    "skin_arm": "skin",
    "skin_leg": "skin",
    "hair": "hair",
    "cloth_upper": "cloth",
    "cloth_coat": "cloth",
    "cloth_skirt": "cloth",
    "accessory_waist": "cloth",
    "accessory_sleeve": "cloth",
    "shoe": "cloth",
    "control": "control",
    "unknown": "cloth",
}

# 件名 stem → role。stem 是拆分工具（part_split.py）发出的件名前缀，
# 也是权重白名单（weight_rebind._ZONE_BONES）的键。
STEM_TO_ROLE = {
    "hair": "hair",
    "hair_long": "hair",
    "hair_tail": "hair",
    "hair_bun": "hair",
    "hair_cap": "hair",
    "head": "skin_head",
    "eye": "skin_head",
    "cloth_top": "cloth_upper",
    "coat": "cloth_coat",
    "cloth_long": "cloth_skirt",
    "skirt": "cloth_skirt",
    "body": "skin_shell",
    "hip": "skin_shell",
    "neck_body": "skin_shell",
    "arm": "skin_arm",
    "hand": "skin_arm",
    "leg": "skin_leg",
    "foot": "skin_leg",
    "shoe": "shoe",
    "other": "",
}


def stem_of(name: str) -> str:
    """件名 → stem（去掉侧别、序号与资产名前缀）。

    `hair_long_R_01` → `hair_long`，`cloth_top_03` → `cloth_top`；
    带资产前缀的整身壳 `Fangnai_Sym_Body` / `Matsuri_Body` / `congyu_body` → `body`。

    前缀容忍的理由：件名带资产名前缀时整串查不到 stem，按名分类会落进 cloth 兜底——
    皮肤壳按布料阈值（3.0）判，而皮肤阈值是 2.0，等于宽 1.5 倍（ADR §十八 的分类口径）。
    做法是**从左往右逐段丢前缀，取第一个命中规范表的后缀**（丢得最少的那段优先）；
    全部不命中时保留整串（小写化），交旧名表覆盖层判。
    """
    parts = str(name).split("_")
    while parts and (parts[-1].isdigit() or parts[-1] in ("L", "R", "M")):
        parts.pop()
    low = "_".join(parts).lower()
    if low in STEM_TO_ROLE:
        return low
    toks = low.split("_")
    for i in range(1, len(toks)):
        # 丢掉的段落里若本身是规范 stem（`Body_hair` 的 body），那是「语义拼接件」，
        # 不是资产名前缀——保留整串，交旧名表判（body_hair 仍算 skin）。
        if any(t in STEM_TO_ROLE for t in toks[:i]):
            break
        cand = "_".join(toks[i:])
        if cand in STEM_TO_ROLE:
            return cand
    return low


def role_of_stem(stem: str) -> str:
    """stem → role 名；不在表内返回空串（判不出）。"""
    return STEM_TO_ROLE.get(str(stem).lower(), "")


def asset_prefix_of(name: str) -> str:
    """件名 → 被丢掉的资产名前缀（`Fangnai_Sym_Body` → `fangnai_sym`；没有前缀返回空串）。

    只作读数与报告用：让「这件被判成 skin 是因为丢了哪段前缀」看得见。
    """
    raw = str(name).split("_")
    while raw and (raw[-1].isdigit() or raw[-1] in ("L", "R", "M")):
        raw.pop()
    low = "_".join(raw).lower()
    if low in STEM_TO_ROLE:
        return ""
    toks = low.split("_")
    for i in range(1, len(toks)):
        if any(t in STEM_TO_ROLE for t in toks[:i]):
            break
        cand = "_".join(toks[i:])
        if cand in STEM_TO_ROLE:
            return "_".join(toks[:i])
    return ""

