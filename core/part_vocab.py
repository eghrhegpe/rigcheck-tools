# -*- coding: utf-8 -*-
"""件语义词表：role 名集合、role→类、stem→role（纯 stdlib，单一真源）

为什么住在 core 而不是 part/：这张表被两个方向都要用——
  - `core/partclass.py`（闸门分类：决定用哪条阈值）在 core；
  - `part/part_roles.py`（角色推断与权重白名单）在 part/。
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
    """件名 → stem（去掉侧别与序号）：`hair_long_R_01` → `hair_long`，`cloth_top_03` → `cloth_top`。"""
    parts = str(name).split("_")
    while parts and (parts[-1].isdigit() or parts[-1] in ("L", "R", "M")):
        parts.pop()
    return "_".join(parts)


def role_of_stem(stem: str) -> str:
    """stem → role 名；不在表内返回空串（判不出）。"""
    return STEM_TO_ROLE.get(stem, "")

