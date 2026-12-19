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


def parent_map(bones):
    """{骨名: 父骨名}；bones 可为 arm.data.bones 或任意带 .name/.parent 的骨列表。"""
    return {b.name: (b.parent.name if b.parent else "") for b in bones}


def children_map(parent_of):
    """{父骨: [直接子骨]}（依赖图父子边的正向索引）。"""
    children = {}
    for n, p in parent_of.items():
        if p:
            children.setdefault(p, []).append(n)
    return children


def descendants(root, parent_of):
    """依赖图查询：root 的全部后代（不含自身）。parent_of = {骨名: 父骨名}。"""
    children = children_map(parent_of)
    out, seen, stack = [], set(), list(children.get(root, ()))
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        out.append(n)
        stack.extend(children.get(n, ()))
    return out


def ancestors(name, parent_of):
    """依赖图查询：name 的祖先链（父→根，不含自身；防环）。"""
    out, seen = [], {name}
    cur = parent_of.get(name, "")
    while cur and cur not in seen:
        seen.add(cur)
        out.append(cur)
        cur = parent_of.get(cur, "")
    return out


def live_closure(bone_names, parent_of, anchors):
    """依赖可达性闭包：anchors ∪ 其全部祖先（只沿 parent_of 反向标活，防环）。"""
    names = set(bone_names)
    live, stack = set(), [n for n in anchors if n in names]
    while stack:
        n = stack.pop()
        if n in live:
            continue
        live.add(n)
        p = parent_of.get(n)
        if p and p in names and p not in live:
            stack.append(p)
    return live


def bone_depth(name, parent_of):
    """骨在父链里的深度（根=0；防环；不在 parent_of 的父视为根）。"""
    d, seen, cur = 0, {name}, parent_of.get(name, "")
    while cur and cur not in seen and cur in parent_of:
        seen.add(cur)
        d += 1
        cur = parent_of.get(cur, "")
    return d


def order_segments(segs, parent_of=None):
    """按骨链顺序排段：给了父表就沿真实父子拓扑（弯曲/倒置/水平骨也能排对），
    否则退回按 z 高度（旧口径，兼容无父表的纯函数调用）。"""
    if not parent_of:
        return sorted(segs, key=lambda s: (-s["top"], seg_suffix_num(s["name"])))
    return sorted(segs, key=lambda s: (bone_depth(s["name"], parent_of),
                                       -s["top"], seg_suffix_num(s["name"])))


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


def weight_matrix_of(ob, only=None):
    """网格顶点组权重矩阵 (order, W)，float64；转发 core.weight.weight_matrix（同源实现）。

    only（可选，名称集合）：只保留这些顶点组列，避免大资产（如 rinze 90k 顶点 × 412 组）
    分配无用的整张稠密矩阵；列值/列序与不过滤时完全一致。"""
    from core.weight import weight_matrix
    gi = {g.name: g.index for g in ob.vertex_groups}
    if only is not None:
        keep = set(only)
        gi = {n: i for n, i in gi.items() if n in keep}
    return weight_matrix(ob.data, gi)


def bound_meshes(arm, need_groups=False):
    """绑定到 arm 的全部网格（Armature 修改器指向它，或 parent==它）；need_groups=True 只取有顶点组的。"""
    import bpy
    out = []
    for ob in bpy.data.objects:
        if ob.type != "MESH" or not len(ob.data.vertices):
            continue
        if need_groups and not ob.vertex_groups:
            continue
        if ob.parent == arm or any(m.type == "ARMATURE" and m.object == arm for m in ob.modifiers):
            out.append(ob)
    return out


def weight_matrix_multi(meshes, only=None):
    """多网格汇总权重矩阵 (order, W)：列=各网格（过滤后）顶点组名的并集（首现序），行按 meshes 拼接。

    拆分件资产（每个小件一份顶点组）只看单件会漏掉大部分覆盖；这里一次读全，仍复用
    weight_matrix_of（core.weight.weight_matrix）这一份实现。only 见 weight_matrix_of。
    先按顶点组名建列并分配总矩阵，再逐件读入，峰值只多一份单件权重矩阵（不再把所有件
    的中间矩阵同时留在内存里）。"""
    keep = None if only is None else set(only)
    orders, names, col_of = [], [], {}
    total = 0
    for ob in meshes:
        order = [g.name for g in ob.vertex_groups if keep is None or g.name in keep]
        orders.append(order)
        for n in order:
            if n not in col_of:
                col_of[n] = len(names)
                names.append(n)
        total += len(ob.data.vertices)
    Wc = np.zeros((total, len(names)), dtype=np.float64)
    r = 0
    for ob, order in zip(meshes, orders):
        if order:
            order2, W = weight_matrix_of(ob, only=order)
            Wc[r:r + W.shape[0], [col_of[n] for n in order2]] = W
        r += len(ob.data.vertices)
    return names, Wc


def seg_project(P, h, t):
    """点到骨段的投影：返回 (dist, u, L)，u∈[0,1] 为最近点在段上的参数，L 为段长（与 P 同单位）。"""
    P = np.asarray(P, dtype=np.float64)
    h = np.asarray(h, dtype=np.float64)
    t = np.asarray(t, dtype=np.float64)
    d = t - h
    L = float(np.linalg.norm(d))
    if L < 1e-12:
        return np.linalg.norm(P - h, axis=1), np.zeros(len(P), dtype=np.float64), 0.0
    u = np.clip(((P - h) @ d) / (L * L), 0.0, 1.0)
    nearest = h + u[:, None] * d
    return np.linalg.norm(P - nearest, axis=1), u, L


def joint_band(P, head_a, tail_a, head_b, tail_b, live, band_mm, radial_q=95.0,
               radial_mul=1.15, min_r_mul=2.0, empty_r_mul=4.0):
    """关节过渡带（定向管状带）：返回 (mask, radius_mm)。

    以 parent(a)→child(b) 关节点为弧长 0：顶点投影到两骨段折线的最近段，
    弧长距关节点 < band_mm 且到折线径向距离 ≤ R 才在带内。
    R 由 live（该两骨合计权重 >0.5 的顶点）到两骨段的距离分位数自适应：
        R = max(quantile(live 距离, radial_q) * radial_mul, min_r_mul * band_mm)
    live 为空时退回 empty_r_mul * band_mm。
    这样：弯曲关节按骨轴定向而非水平截面；粗壮肢体/深层关节（皮肤离骨轴远于 band_mm）
    也能取到真正的关节环；左右腿同高时由径向 R 相互排除。
    """
    P = np.asarray(P, dtype=np.float64)
    live = np.asarray(live, dtype=bool)
    if len(live) != len(P):
        raise ValueError("live 掩码长度必须与 P 一致")
    da, ua, La = seg_project(P, head_a, tail_a)
    db, ub, Lb = seg_project(P, head_b, tail_b)
    arc = np.where(db < da, ub * Lb, (ua - 1.0) * La)
    rad = np.minimum(da, db)
    if live.any():
        R = max(float(np.percentile(rad[live], radial_q)) * radial_mul, min_r_mul * band_mm)
    else:
        R = empty_r_mul * band_mm
    mask = (np.abs(arc) < band_mm) & (rad <= R)
    return mask, float(R)


def point_seg_dist(P, a, b):
    """点到骨段距离（转发 core.geom.seg_dist，全仓唯一实现；P 为 N×3 或单点）。"""
    from core.geom import seg_dist
    return seg_dist(P, a, b)


def mesh_coords_local(ob):
    """网格顶点在其**自身局部空间**的坐标（N×3 float64）。"""
    me = ob.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    return co.reshape(-1, 3)


def _apply(M, co):
    return co @ M[:3, :3].T + M[:3, 3]


def mesh_coords_world(ob):
    """网格顶点世界坐标（N×3 float64）：局部坐标经 ob.matrix_world。"""
    return _apply(np.array(ob.matrix_world, dtype=np.float64), mesh_coords_local(ob))


def mesh_coords_in_space(ob, arm):
    """网格顶点坐标统一到**骨架局部空间**（N×3 float64）：mesh 世界坐标 → arm.matrix_world⁻¹。

    Space Contract：骨骼 head_local/tail_local 在骨架局部空间，网格 v.co 在网格局部空间，
    两者只在各自 object 变换一致时才碰巧可比较——这里做显式转换，不做隐式假设。
    """
    M = np.array(arm.matrix_world.inverted() @ ob.matrix_world, dtype=np.float64)
    return _apply(M, mesh_coords_local(ob))


def armature_of_mesh(ob):
    """网格绑定的第一个 Armature 修改器所指骨架；没有返回 None。"""
    for m in ob.modifiers:
        if m.type == "ARMATURE" and m.object is not None:
            return m.object
    return None


def largest_armature():
    """场景里骨数最多的 ARMATURE 对象；没有返回 None（多骨架资产统一选择口径）。"""
    import bpy
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    return max(arms, key=lambda a: len(a.data.bones)) if arms else None


def skinned_target(ob=None, arm=None, tag="CHAIN"):
    """选被测蒙皮目标：返回 (label, arm, meshes)。

    职责单源：scan / cov 等检测器不再各写一份「种子网格 → 骨架 → 汇总哪些网格」的选择与报错。
    ob=None：取场景里顶点最多的带 Armature 修改器网格当种子（没有 → RuntimeError tag-NO-MESH）；
      未给 arm 时用种子网格的 Armature 修改器（没有 → tag-NO-ARM）；meshes 汇总绑定到该骨架的
      全部网格（拆分件资产必须看全部件；bound_meshes 意外为空时退回 [seed]）。
    ob!=None：只测该件；未给 arm 时用它的 Armature 修改器。
    """
    if ob is None:
        from core.scene_boot import pick_largest_skinned_mesh
        seed = pick_largest_skinned_mesh(default=None)
        if seed is None:
            raise RuntimeError("%s-NO-MESH 场景里没有蒙皮网格" % tag)
        if arm is None:
            arm = armature_of_mesh(seed)
            if arm is None:
                raise RuntimeError("%s-NO-ARM 网格 %s 没有指向骨架的 Armature 修改器" % (tag, seed.name))
        return seed.name, arm, (bound_meshes(arm) or [seed])
    if arm is None:
        arm = armature_of_mesh(ob)
        if arm is None:
            raise RuntimeError("%s-NO-ARM 网格 %s 没有指向骨架的 Armature 修改器" % (tag, ob.name))
    return ob.name, arm, [ob]


def leg_chain_names(arm):
    """骨架里所有腿链相关骨名（thigh/shin/foot/toe 两侧任意 .NNN），供权重矩阵按需取列。"""
    names = set(arm.data.bones.keys())
    out = []
    for side in ("L", "R"):
        for kind in KINDS_ORDER:
            out.extend(discover_seg_names(kind, side, names))
    return out


def leg_segments(arm, side, world=True):
    """该侧腿链（thigh→shin→foot→toe，任意 .NNN）骨段：[(name, head, tail)]（numpy float64）。

    world=True 给世界空间（网格世界坐标比较用）；False 给骨架局部空间。
    """
    M = np.array(arm.matrix_world, dtype=np.float64) if world else None
    names = set(arm.data.bones.keys())
    pm = parent_map(arm.data.bones)
    got = []
    for kind in KINDS_ORDER:
        for n in discover_seg_names(kind, side, names):
            b = arm.data.bones[n]
            got.append((bone_depth(n, pm), seg_suffix_num(n), n,
                        np.array(b.head_local[:], dtype=np.float64),
                        np.array(b.tail_local[:], dtype=np.float64)))
    got.sort(key=lambda r: (r[0], r[1]))
    out = []
    for _d, _s, n, h, t in got:
        if M is not None:
            h, t = _apply(M, h.reshape(1, 3))[0], _apply(M, t.reshape(1, 3))[0]
        out.append((n, h, t))
    return out


def bone_geo_mm(arm, names=None):
    """{骨名: (head_z_mm, tail_z_mm)}，骨架局部空间。"""
    out = {}
    for b in arm.data.bones:
        if names is not None and b.name not in names:
            continue
        out[b.name] = (b.head_local.z * 1000.0, b.tail_local.z * 1000.0)
    return out