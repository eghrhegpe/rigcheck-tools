"""探针集策略：由**件的 role 声明**决定，不由它此刻的权重决定。

存在理由（ADR §二十.8.1）：unicorn cloth_top 窄基底把臂骨摘掉后探针从 7 根掉到 3 根，
同一件同一姿势读出 1.9 → 4.9 —— 尺跟着实验跑了。判据应该是「这件该弯哪些骨」，
而不是「这件此刻吃到了哪些骨」。
属于纯函数：不读场景，只吃 role/side/骨架骨名列表，因此可单测。
"""
from __future__ import annotations

TORSO_PROBES = ("DEF-spine.002", "DEF-spine.003", "DEF-spine.004")
ARM_PROBES = ("DEF-upper_arm.L", "DEF-upper_arm.R", "DEF-forearm.L", "DEF-forearm.R")

# 这些 role 在语义上就是「包住手臂的布」，必须弯臂；与它们实际吃到几根臂骨无关
ARM_PROBE_ROLES = ("accessory_sleeve", "cloth_upper", "cloth_coat")


def probes_for(role, side=None, bones=None, torso=TORSO_PROBES) -> tuple[str, ...]:
    """role → 探针骨集合。bones 只用来**裁剪到骨架真有的骨**，不用来决定要不要弯臂。"""
    bones = set(bones or ())
    out = {b for b in torso if not bones or b in bones}
    if role in ARM_PROBE_ROLES:
        out |= {b for b in ARM_PROBES if not bones or b in bones}
    return tuple(sorted(out))
