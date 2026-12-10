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
