# -*- coding: utf-8 -*-
"""shell_groups.py — shell 族的「按量化位置分组面」共享核心。

只做一件事：把面按「共享 round(坐标,4)」连成壳，并给壳**面首见序**编号。
两个消费者各自装配自己的输出（ndarray ↔ list、`verts` 字段、round4 取整、JSON），
本模块一律不管——所以这里没有 `with_verts` / `round_to` / `as_list` 这类开关。

为什么不上提到 `core/topo.py`：round(坐标,4) 是这一族的**键语义**，不是通用拓扑原语的职责。
`core/topo.py` 的约定是「邻接判据一律由调用方给」；坐标键同理，留在族内。

迁移来源（2026-12-15）：`shell_key.shells` 与 `shell_bbox_match.shells` 曾各自持有一段
逐字同构的分组实现（建键 → 三角内星形并 → 取根 → 每面壳号），两份唯一差别是并查集方向
（ra→rb / rb→ra，不影响分区）与编号策略（首见序 / set 哈希序）。此处统一为核心，
编号统一为首见序；`shell` 只在本次运行内有效，不是持久身份。

已知边界：`F` 需能被 `F[sid == s]` 掩码（ndarray 或同构 list-of-3）；quad 的第 4 个及
后续顶点**不参与**连接（只 union t0-t1、t1-t2），这是既有行为（GEO-001），不是本模块的设计规范。
"""
from __future__ import annotations

import numpy as np

import os as _os, sys as _sys   # noqa: E402  族目录引导
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
from core.topo import lazy_union_find  # noqa: E402


def groups(V, F):
    """面 → 壳的分组。返回 `(sid, n)`：`sid` 是 int64 面标签（0..n-1），`n` 是壳数。

    契约：
      · 键 = `tuple(np.round(V[i], 4).tolist())`，同键即同节点（量化焊，不是距离焊）
      · 节点懒建：只有被面触达的键才成为节点，未引用顶点不建节点、不占壳号
      · 连接 = 三角内星形并：`t0-t1`、`t1-t2`
      · 编号 = 面首见序（遍历面列表，某个壳第一次出现时领下一个号）
      · 不返回 `verts`、不做 ndarray/list 转换、不算 bbox/centroid、不碰 JSON
    """
    find, union, _ = lazy_union_find()
    keys = [tuple(np.round(V[i], 4).tolist()) for i in range(len(V))]
    for t in F:
        union(keys[int(t[0])], keys[int(t[1])])
        union(keys[int(t[1])], keys[int(t[2])])
    roots = [find(keys[int(t[0])]) for t in F]
    ids = {}
    for r in roots:                     # 面首见序：不排序、不枚举 set
        if r not in ids:
            ids[r] = len(ids)
    sid = np.asarray([ids[r] for r in roots], dtype=np.int64)
    return sid, len(ids)