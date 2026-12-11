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

CLASSES = ("skin", "hair", "cloth", "control")

SKIN = ("leg_", "body", "head_", "arm_", "hand_", "foot_",
        "face", "neck_head", "eye", "brow", "lash", "mouth", "iris", "glint")
HAIR = ("hair_long", "hair_tail", "hair_bun", "hair_cap")
CONTROL = ("wgt", "control", "ctrl", "empty")


def classify(name):
    """件名 → `skin` / `hair` / `cloth` / `control`（大小写不敏感的前缀/裸名匹配）。"""
    n = str(name).lower()
    if n.startswith(CONTROL):
        return "control"
    if n.startswith(HAIR):
        return "hair"
    if n == "head" or n.startswith(SKIN):
        return "skin"
    return "cloth"
