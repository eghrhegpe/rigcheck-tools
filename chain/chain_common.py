# -*- coding: utf-8 -*-
"""chain 族公共实现：骨段枚举、权重矩阵、空间转换、点到骨段距离（唯一来源）。

锐评整改（2026-12-19）前，resolve / cov / gap 三家各自枚举后缀（.001 / .002 / .003），
同一资产交给三个检测器会拿到三条不同的链；权重矩阵、点到骨段距离、左右侧判定也各写一份。
这里只放不依赖 bpy 对象状态的纯函数（bpy 读入集中在各脚本里显式调用）。
"""
from __future__ import annotations

import re

import numpy as np

KINDS_ORDER = ["thigh", "shin", "foot", "toe"]
#: 兼容旧常量；解析按**实际存在**的 .NNN 全收，不再受这张表长度限制（.004 起旧版会漏）
SUFFIXES = ("", ".001", ".002", ".003")

_SEG_FMT = "DEF-%s.%s%s"


def seg_names(kind, side):
    """枚举一根根骨的全部分段名（旧接口，仅列 SUFFIXES 四项）。"""
    return [_SEG_FMT % (kind, side, suf) for suf in SUFFIXES]


def seg_suffix_num(name):
    """段名尾号：根骨 0，.001 → 1，.004 → 4。"""
    tail = name.rsplit(".", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def discover_seg_names(kind, side, names):
    """全部已存在的同根段（根骨 + 任意 .NNN）。按段号升序；空列表=该侧该 kind 无骨。"""
    pat = re.compile(r"^DEF-%s\.%s(\.\d+)?$" % (re.escape(kind), re.escape(side)))
    got = [n for n in names if pat.match(n)]
    got.sort(key=seg_suffix_num)
    return got


def descendants(root, parent_of):
    """依赖图查询：root 的全部后代（不含自身）。parent_of = {骨名: 父骨名}。"""
    children = {}
    for n, p in parent_of.items():
        if p:
            children.setdefault(p, []).append(n)
    out, seen, stack = [], set(), list(children.get(root, ()))
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        out.append(n)
        stack.extend(children.get(n, ()))
    return out


def response_mismatches(resp, want_parent, names):
    """骨骼响应矩阵对照参照拓扑：返回 (missing, extra)。

    resp: {被扰骨 i: set(发生响应的骨 j)}（不含 i 自身）；want_parent: {骨名: 期望父名}。
    missing = 参照树里 i 的后代没响应；extra = 非后代却响应（约束串扰/挂错父骨）。
    """
    missing, extra = [], []
    for i in names:
        exp = set(descendants(i, want_parent))
        got = set(resp.get(i, ()))
        got.discard(i)
        missing.extend((i, j) for j in sorted(exp - got))
        extra.extend((i, j) for j in sorted(got - exp))
    return missing, extra


def sibling_leaks(resp, fork):
    """分叉兄弟互扰：FORK 内任意 (a,b) 在扰动 a 时 b 有响应 → 疑似被挂成串联子骨。"""
    out = []
    fork = list(fork)
    for a in fork:
        for b in fork:
            if a != b and b in resp.get(a, ()):
                out.append((a, b))
    return out


def weight_matrix_of(ob):
    """网格顶点组权重矩阵 (order, W)，float64；转发 core.weight.weight_matrix（同源实现）。"""
    from core.weight import weight_matrix
    gi = {g.name: g.index for g in ob.vertex_groups}
    return weight_matrix(ob.data, gi)


def point_seg_dist(P, a, b):
    """点到骨段距离（转发 core.geom.seg_dist，全仓唯一实现；P 为 N×3 或单点）。"""
    from core.geom import seg_dist
    return seg_dist(P, a, b)


def mesh_coords_in_space(ob, arm):
    """网格顶点坐标统一到**骨架局部空间**（N×3 float64）：mesh 世界坐标 → arm.matrix_world⁻¹。

    Space Contract：骨骼 head_local/tail_local 在骨架局部空间，网格 v.co 在网格局部空间，
    两者只在各自 object 变换一致时才碰巧可比较——这里做显式转换，不做隐式假设。
    """
    me = ob.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    M = np.array(arm.matrix_world.inverted() @ ob.matrix_world, dtype=np.float64)
    return co @ M[:3, :3].T + M[:3, 3]


def bone_geo_mm(arm, names=None):
    """{骨名: (head_z_mm, tail_z_mm)}，骨架局部空间。"""
    out = {}
    for b in arm.data.bones:
        if names is not None and b.name not in names:
            continue
        out[b.name] = (b.head_local.z * 1000.0, b.tail_local.z * 1000.0)
    return out