# -*- coding: utf-8 -*-
"""件分类（skin / hair / cloth / control）的唯一实现。

为什么它该在 core：这个判断决定**用哪条阈值**——G6/G6t 的 p99.9 上限、尖刺占比上限、
`bind_audit` 的拉伸阈值，全都按类取。类判错，阈值就是错的，读数再准也没意义。

历史上它住在 `pose_sweep.py`，而 `pose_sweep` 顶层 `import core.eval`（进而 import bpy），
于是这个纯字符串判断在 CI 里根本 import 不到——`test_pose_sweep.py` 的 docstring 写着
"纯函数，不需要 bpy"，实际上没有 Blender 一跑就 ModuleNotFoundError。

两条刻在表上的判据（都不是审美，是踩出来的）：

1. `head`（裸名）必须算皮肤。旧表只有 `head_` 前缀，拆件后的裸 `head` 掉进 cloth 桶，
   脊柱弯折下的颈部皮肤撕裂被当成「布料撕裂」判红（ADR §二十.24：matsuri G6t 3.36 的
   99/108 条热边全在 head）。
2. 控点/空件单独成 `control`，不进 skin/hair/cloth。前缀表曾把 `WGT-RIG-*` 这类 32 顶点
   控点算成 cloth，每资产 132 件，cloth 桶的 worst 被零形变件稀释（出现过 p99.9 1.000 的假绿，ADR §十九）。
"""
from __future__ import annotations

import sys as _sys
import os as _os

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from core import part_vocab as _vocab  # noqa: E402

CLASSES = _vocab.CLASSES

SKIN = ("leg_", "body", "head_", "arm_", "hand_", "foot_",
        "face", "neck_head", "eye", "brow", "lash", "mouth", "iris", "glint")
HAIR = ("hair_long", "hair_tail", "hair_bun", "hair_cap")
CONTROL = ("wgt", "control", "ctrl", "empty")

# 几何 role 覆盖态（`--roles` 打开后由 core.part_features.enable_role_classification 写入）。
# 唯一一份：pose_sweep / bind_audit / pose_prims 都读写这里，禁止各自缓存。
_ROLE_CLASS = {}


def set_role_classes(cls):
    """更新几何 role 覆盖表（传空/None 清空）。"""
    _ROLE_CLASS.clear()
    _ROLE_CLASS.update(cls or {})


def klass(name):
    """有效形变桶：几何 role 覆盖优先，否则回落到 `classify(name)`。"""
    if _ROLE_CLASS:
        c = _ROLE_CLASS.get(name)
        if c:
            return c
    return classify(name)


def classify_role(role: str) -> str:
    """role → 形变桶（skin/hair/cloth/control）。未知 role 落 cloth（与旧名表同）。"""
    return _vocab.ROLE_CLASS.get(role, "cloth")


def classify_legacy(name: str) -> str:
    """旧名表口径（前缀/裸名匹配）——保留作覆盖层与漂移对照。"""
    n = str(name).lower()
    if n.startswith(CONTROL):
        return "control"
    if n.startswith(HAIR):
        return "hair"
    if n == "head" or n.startswith(SKIN):
        return "skin"
    return "cloth"


def classify(name):
    """件名 → `skin` / `hair` / `cloth` / `control`。

    先走规范词表（stem → role → 类），认不出的件名再落旧名表覆盖层
    （`face` / `brow` / `lash` / `iris` / `glint` / `WGT-*` 这类没有 role 的名字）。
    规范词表与旧名表不一致时以规范表为准，差异用 `diff()` 查。
    """
    role = _vocab.role_of_stem(_vocab.stem_of(name))
    if role:
        return classify_role(role)
    return classify_legacy(name)


def diff(names):
    """规范词表口径 vs 旧名表口径的差异清单（漂移检测）。

    返回 [{"name","new","old"}]；空清单 = 两套口径一致。
    """
    out = []
    for n in names:
        new = classify(n)
        old = classify_legacy(n)
        if new != old:
            out.append({"name": n, "new": new, "old": old})
    return out
