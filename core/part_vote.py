# -*- coding: utf-8 -*-
"""件级归属投票：整件归属由件决定，不由逐顶点距离决定。

为什么需要（接 docs/1081 §三）：同一片袖子垂在胯侧、离股骨 15mm，逐顶点判距会把一半分给
`thigh`、一半给 `forearm`，抬臂 60° 时相邻两点撕开 164.1mm。把连通壳当一个整体投票，
归属明确的整壳直接锁定候选骨，问题消失。

两个调用点（同一原理、不同阶段）：
  - 绑定时（`rig_stub --weight zone` v3）：投票结果直接限制候选骨；
  - 已绑后（`part_retarget.py`）：按命名件把被外链骨吃掉的质量守恒地改派回去。
本模块只提供判据，不碰权重——阶段差异留在调用方。

阈值是结构比例，不是调出来的常数：`min_pts` 小于它就是零碎小件（不该靠投票定归属），
`min_frac` 是「多数」的定义。实测丛雨校服 v4：1,947 壳 / 143 壳被锁（arm.L 11、arm.R 18、
leg.L 17、leg.R 30、torso 67）；刀服 v4：1,837 壳 / 146 壳被锁。
"""
from __future__ import annotations

import numpy as _np

from core.topo import components

# 骨名 → 链。允许 DEF- 前缀与 .L/_L/.R/_R 后缀两种写法（Rigify 与 MMD 转写各一种）。
_CHAIN_OF_ROLE = (
    ("shoulder", "arm"), ("upper_arm", "arm"), ("forearm", "arm"), ("hand", "arm"),
    ("thigh", "leg"), ("shin", "leg"), ("foot", "leg"), ("toe", "leg"),
)


def chain_of_bone(name):
    """骨名 → 'arm.L' / 'arm.R' / 'leg.L' / 'leg.R' / 'torso'（认不出的一律 torso）。"""
    nm = name[4:] if name.startswith("DEF-") else name
    side = ""
    if nm.endswith(".L") or nm.endswith("_L"):
        side, nm = "L", nm[:-2]
    elif nm.endswith(".R") or nm.endswith("_R"):
        side, nm = "R", nm[:-2]
    for role, kind in _CHAIN_OF_ROLE:
        if nm == role or nm.startswith(role):
            return "%s.%s" % (kind, side) if side else kind
    return "torso"


def vote(n, edges, chain_of_vertex, min_pts=50, min_frac=0.60, by="shell",
         dominance=1.5, floor_frac=0.50):
    """按壳投票。

    chain_of_vertex: 长度 n 的可索引序列，元素是 `chain_of_bone` 的输出。
    → (labels, shell_chain, stats)
      labels       每顶点所属壳编号（0..k-1，按壳大小降序，来自 core.topo.components）
      shell_chain  {壳编号: 链名}，只含过阈值的壳（by="shell"，默认）或带（by="band"，实测更差）
      stats        {'shells', 'vetoed', 'by_chain': {链: 壳数}, 'verts_locked'}
    """
    n = int(n)
    if by == "band":
        return _vote_band(n, edges, chain_of_vertex, min_pts)
    labels, sizes = components(n, edges)
    if n == 0 or len(labels) == 0:
        return _np.zeros(0, dtype=_np.int64), {}, {"shells": 0, "vetoed": 0, "by_chain": {}, "verts_locked": 0}
    k = int(labels.max()) + 1
    names = sorted({str(c) for c in chain_of_vertex})
    idx = {c: i for i, c in enumerate(names)}
    code = _np.fromiter((idx[str(chain_of_vertex[i])] for i in range(n)), dtype=_np.int64, count=n)
    table = _np.zeros((k, len(names)), dtype=_np.int64)
    _np.add.at(table, (labels, code), 1)
    shell_chain, by_chain = {}, {}
    for lab in range(k):
        tot = int(table[lab].sum())
        if tot < int(min_pts):
            continue
        j = int(table[lab].argmax())
        top = table[lab, j] / tot
        second = _np.sort(table[lab])[-2] / tot if len(names) > 1 else 0.0
        # 绝对多数（min_frac）或「过半 + 领先 1.5×」都算归属明确。
        # 实测刀服 v4 的袖+上身壳：arm.L 0.54 / torso 0.30 / leg.L 0.15 —— 0.54 明显是多数，
        # 却被 0.60 卡掉，退化成逐顶点判距后 arm 60° 撕到 118.6mm。
        if top >= float(min_frac) or (top >= float(floor_frac) and second > 0 and top / second >= float(dominance)):
            ch = names[j]
            shell_chain[lab] = ch
            by_chain[ch] = by_chain.get(ch, 0) + 1
    verts_locked = int(sum(int(sizes[lab]) for lab in shell_chain))
    stats = {"shells": k, "vetoed": len(shell_chain), "by_chain": by_chain, "verts_locked": verts_locked}
    return labels, shell_chain, stats


def _vote_band(n, edges, chain_of_vertex, min_pts):
    """带投票（v4，默认）：只在**同链的边**上连通。

    为什么壳投票在长袖件上失效（docs/1082 §二）：宽袖与衣身是同一个壳，壳内混合
    60% 多数投不出来，整壳不锁；退回逐顶点判距后，腿侧顶点还能拿到 2.5×dmin 内的
    前臂权重（实测 `thigh.R .54 + forearm.R .35`）。
    带投票不追求「整件一个归属」，只保证**一片连通同链区不许分家**，从而封死跨链次权重。
    """
    import numpy as _np
    n = int(n)
    arr = _np.asarray(list(chain_of_vertex)[:n] if n else [], dtype=object)
    if n == 0:
        return _np.zeros(0, dtype=_np.int64), {}, {"shells": 0, "vetoed": 0, "by_chain": {}, "verts_locked": 0}
    codes, names = [], []
    idx = {}
    for i in range(n):
        c = str(chain_of_vertex[i])
        if c not in idx:
            idx[c] = len(names)
            names.append(c)
        codes.append(idx[c])
    codes = _np.array(codes, dtype=_np.int64)
    E = _np.asarray(edges, dtype=_np.int64).reshape(-1, 2) if len(edges) else _np.zeros((0, 2), dtype=_np.int64)
    keep = codes[E[:, 0]] == codes[E[:, 1]] if len(E) else _np.zeros(0, dtype=bool)
    labels, sizes = components(n, E[keep])
    k = int(labels.max()) + 1
    band_chain = {}
    for lab in range(k):
        members = _np.nonzero(labels == lab)[0]
        if len(members) < int(min_pts):
            continue
        band_chain[lab] = names[int(codes[members[0]])]
    by_chain = {}
    for ch in band_chain.values():
        by_chain[ch] = by_chain.get(ch, 0) + 1
    verts_locked = int(sum(int(sizes[lab]) for lab in band_chain))
    stats = {"shells": k, "vetoed": len(band_chain), "by_chain": by_chain, "verts_locked": verts_locked}
    return labels, band_chain, stats
