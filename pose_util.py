# -*- coding: utf-8 -*-
"""pose_util.py — 摆骨之前先「静音约束」，否则 rigify 上摆了个寂寞

**这是 2026-12-07 的一次真假绿**：`pose_shot` / `pose_sweep` 都是直接改
`arm.pose.bones[x].rotation_euler` 来摆姿。但 rigify 生成的 `DEF-*` 骨上挂着
`COPY_TRANSFORMS`（source=骨架自身），约束每帧把 pose 覆盖回原样，于是：

  - `pose_shot` 渲 4 个状态，画面**一动不动** → 被读成「手臂没有权重」；
  - `pose_sweep` 扫 49 格全是 `1.00×` → 被读成「这个 rig 扛得住动作」。

两次读数都是错的：把该骨的约束静音后，`DEF-upper_arm.L` 转 20° 位移 26.7mm /
4,596 个顶点。**不是骨头死了，是测法被约束吃了。**

用法（每个进程内记账，测完必须还原）：

    import pose_util
    pose_util.mute(pb)        # 进测前
    ... 摆姿 / 渲染 / 量读数 ...
    pose_util.unmute_all()    # 出测后（`clear()` 里调一次就够）

只静音传进来的那根骨；父骨上的约束不动（父骨被驱动不影响子骨**局部**旋转的增量）。
"""
SAVED = {}


def mute(pb):
    """静音该 pose bone 的全部约束，首次调用时记下原始 mute 状态。返回静音个数。"""
    key = id(pb)
    if key not in SAVED:
        SAVED[key] = (pb, [(c, c.mute) for c in getattr(pb, "constraints", [])])
    n = 0
    for c in getattr(pb, "constraints", []):
        c.mute = True
        n += 1
    return n


def unmute_all():
    """还原所有被静音的约束（幂等）。返回还原个数。"""
    n = 0
    for pb, items in SAVED.values():
        for c, m0 in items:
            c.mute = m0
            n += 1
    SAVED.clear()
    return n


def muted_bones():
    """当前被静音的骨名（按名排序，方便打印）。"""
    return sorted(getattr(pb, "name", "?") for pb, _ in SAVED.values())
