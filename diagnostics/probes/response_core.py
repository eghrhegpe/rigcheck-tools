# -*- coding: utf-8 -*-
"""diagnostics/probes/response_core.py — `response_probe` 的纯判据（无 bpy，单测钉住）。

为什么单独拆出来：`response_probe.py` 一进来就 import bpy，系统 python 导不进去，
判据就没法钉住。这里只放"给定数字该不该报"的规则。
"""
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import numpy as np

REGION = {
    "head": ("spine.005", "spine.006"),
    "arm": ("shoulder", "upper_arm", "forearm", "hand", "palm", "thumb",
            "f_index", "f_middle", "f_ring", "f_pinky"),
    "leg": ("thigh", "shin", "foot", "toe", "pelvis"),
    "spine": ("spine.001", "spine.002", "spine.003", "spine.004", "breast"),
}
ARM_LIKE = ("arm", "hand", "palm", "thumb", "forearm")


__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.geom import seg_dist  # noqa: E402  （唯一实现在 core/geom.py；原本地副本已删）


def anchors_by_vote(votes, top=2):
    """{骨: 最近顶点票数} → 候选骨（票数最高的 top 根）。

    为什么不用"均值距离"：小骨（`DEF-shoulder` 只有 3cm）离任何壳都近，芦花的肩帽、
    丛雨的头顶件都会被它抢走；发骨从肩上垂下来时也会把臂件抢走（`hair_long_L_01_01`
    成了 `arm_L_03` 的"最近骨"）。改成**逐顶点最近骨投票**：一根骨只有真的"穿过"这件
    才会拿到票。
    """
    if not votes:
        return []
    order = sorted(votes.items(), key=lambda kv: -kv[1])
    keep = [b for b, n in order[:top] if n > 0]
    return keep


def anchors(means, k):
    """{骨: 均值距离} → 最近骨候选（≤ k × 最小距离）。

    壳类件离体内骨本来就远（芦花外套到上臂 135mm、裙摆到小腿 108mm），
    用绝对半径会把它们全漏掉，所以按"相对最近"取候选。
    """
    if not means:
        return []
    lo = min(means.values())
    return sorted(b for b, d in means.items() if d <= lo * k)


def region_of(bone):
    """骨名 → 身体区（head/arm/leg/spine）。比"距离"更抗壳类件的厚度。"""
    tail = bone.split("DEF-")[-1]
    core = tail.lstrip("_").split(".")[0].split("_")[0]
    for reg, keys in REGION.items():
        if core in keys or any(k in bone for k in keys):
            return reg
    return "?"


def owner_off(dominant, anchor_list, means=None, ratio=3.0):
    """主导骨不在最近骨候选里、且跨了身体区（或距离远超最近）→ 挂到了够不着的骨。

    只按候选集会误报长裙：裙摆主导骨是 `thigh`、最近骨是 `shin`（同属 leg 区，正常）。
    芦花外套则是 head 区（spine.006）主导、最近骨在 arm 区 —— 跨区才是真错绑。
    """
    if dominant in anchor_list:
        return False
    regs = {region_of(b) for b in anchor_list}
    if anchor_list and region_of(dominant) not in regs:
        return True                      # 跨身体区 → 直接判错绑（外套挂头骨）
    if means is None or not means:
        return False                     # 同区又没距离 → 不报（避免长裙这类噪声）
    lo = min(means.values())
    return means.get(dominant, 1e9) > lo * ratio


def rigid(r, rmin, p95_mm=None, min_mm=20.0):
    """名义上挂在这根骨、实际几乎不动。

    为什么要加绝对门槛：跨关节的件（肩帽、颈圈、脚背）质心就在转轴附近，R 天然低
    （丛雨 `head_11` R=0.15 但 p95 22.9mm，是正常的）。只看 R 会把它们全报成"挂了个寂寞"。
    """
    if p95_mm is not None and p95_mm < min_mm:
        return True
    return r < rmin


def class_hint(part, anchor_bone):
    """最近骨是手臂链、件名却不是 arm/hand → 多半是袖子/外套，白名单里必须有手臂骨。"""
    if not anchor_bone:
        return False
    a0 = anchor_bone.lower()
    return any(k in a0 for k in ARM_LIKE) and not any(k in part.lower() for k in ARM_LIKE)


def arc_mm(bone_len, deg):
    """骨末端转过 deg 度的弦长（mm）。"""
    return 2.0 * np.sin(np.radians(deg) / 2.0) * bone_len * 1000.0


def response_r(p95_mm, bone_len, deg):
    arc = arc_mm(bone_len, deg)
    return (p95_mm / arc) if arc > 0 else 0.0
