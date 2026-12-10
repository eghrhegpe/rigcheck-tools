# -*- coding: utf-8 -*-
"""蒙皮权重读取的单一实现。

`read_weights(ob, names)`：按顶点组名取权重，返回 {name: float64 数组(len(vertices))}。
带 * 的细节都是历史行为，改一个字都会让下游读数变：没找到的组直接缺席（不是零数组）、
同名组按最后出现的 index 走、一个顶点挂多个组时逐组覆盖。
"""
import numpy as _np


def read_weights(ob, names):
    idx = {g.name: g.index for g in ob.vertex_groups}
    n = len(ob.data.vertices)
    out = {nm: _np.zeros(n) for nm in names if nm in idx}
    for v in ob.data.vertices:
        for gr in v.groups:
            for nm, arr in out.items():
                if gr.group == idx[nm]:
                    arr[v.index] = gr.weight
    return out


def weight_vec(me, gi):
    """单个顶点组 index 的权重向量（长度 = len(me.vertices)）。

    `gi < 0`（组不存在，调用方惯例用 `.get(name, -1)`）→ 全零向量，不抛异常。
    逐顶点逐组扫描、`g.group == gi` 精确匹配：与 `read_weights` 的差别只在"缺席给零"
    而不是"缺席不给键"，两者不可互换（下游一律按定长数组算下标）。
    """
    w = _np.zeros(len(me.vertices))
    if gi is None or gi < 0:
        return w
    for v in me.vertices:
        for g in v.groups:
            if g.group == gi:
                w[v.index] = g.weight
    return w


def weight_matrix(me, gi_map):
    """多骨权重矩阵：返回 `(order, W)`，`W[i, j]` = 顶点 i 在 `gi_map[order[j]]` 组的权重。

    `order` 保持传入字典的键序（调用方按 `BONES` 顺序建 dict，列序即由此确定，别改）。
    一遍顶点扫描 + 反向表，比逐列各扫一遍快一个量级，读数逐元素相同（float64）。
    """
    order = list(gi_map.keys())
    jof = {gi_map[n]: j for j, n in enumerate(order)}
    W = _np.zeros((len(me.vertices), len(order)), dtype=_np.float64)
    for v in me.vertices:
        for g in v.groups:
            j = jof.get(g.group)
            if j is not None:
                W[v.index, j] = g.weight
    return order, W
