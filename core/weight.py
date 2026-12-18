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


# 腿面判定阈值：顶点上 DEF-thigh*+DEF-shin* 权重和 > 此值 → 该顶点算腿皮，
# 「三个顶点都是腿皮」的多边形才进腿面集（裙×腿求交的另一半）。
# 此前 9 处各写 0.35（skirt_ab_qa / skirt_collide / skirt_pushout×3 / skirt_ring_bind /
# skirt_thighbind / skirt_topo_pipeline / verify_delivery），且 wt 推导式在 5 处逐字复制。
# 注意别与另外两个 0.35 混：SUSPECT_BONE_SHARE（跨半身骨）、part_audit 的杂质率。
LEG_FACE_W = 0.35
# 算「腿皮」的骨名前缀。用 startswith 而不是精确组名：DEF-thigh.L/.R/.001 都算。
LEG_FACE_BONES = ("DEF-thigh", "DEF-shin")


def leg_face_weight(me, gn):
    """每顶点 thigh+shin 权重和。`gn` = {vertex_group_index: name}。

    **唯一实现**。5 个 skirt 脚本此前各写一遍同一行推导式——改一处漏一处，
    同一条裙就会算出两种穿模率。本函数只给权重和、不做判定（`> LEG_FACE_W` 在调用方），
    这样顶点级（`wt[i]`）与面级（`all(wt[i] for i in p.vertices)`）共用同一组数。

    `skirt_collide` 的 `th` 索引集合版、`skirt_topo_pipeline` 的预分配填充版仍是各自
    历史写法：前者按「组 index 是否在集合里」判定，与 startswith 等价但要在调用点
    先建集合；后者边算边填空。二者结果相同，未强行改写以免动 Blender 侧数值路径。
    """
    return [sum(g.weight for g in v.groups if gn[g.group].startswith(LEG_FACE_BONES))
            for v in me.vertices]



def lbs_full(mesh, region, rest_m, pose_m, rest_v):
    """region 顶点的全权重 LBS 世界坐标（float64；4 处探针逐字重复后收敛）。"""
    full = _np.zeros((len(region), 3))
    vgs = mesh.vertex_groups
    verts = mesh.data.vertices
    dmat = {}
    for k, i in enumerate(region):
        gs = [(vgs[g.group].name, g.weight) for g in verts[i].groups
              if g.weight > 0 and vgs[g.group].name in pose_m]
        tot = sum(w for _, w in gs) or 1.0
        p = _np.zeros(3)
        for n, w in gs:
            dd = dmat.get(n)
            if dd is None:
                dd = pose_m[n] @ _np.linalg.inv(rest_m[n])
                dmat[n] = dd
            p += (w / tot) * ((dd[:3, :3] @ rest_v[i]) + dd[:3, 3])
        full[k] = p
    return full



def weight_index_set(ob, names):
    """按组名集合取组 index（同名多组时沿用 dict 后写覆盖语义）。"""
    gi = {g.name: g.index for g in ob.vertex_groups}
    return {gi[n] for n in names if n in gi}


def count_weighted(me, group_indices, threshold=0.5):
    """统计顶点在给定组 index 集合上的权重和 > threshold 的顶点数。"""
    idx = set(group_indices)
    return sum(1 for v in me.vertices
               if sum(g.weight for g in v.groups if g.group in idx) > threshold)



def best_weighted_mesh(meshes, names):
    """按给定组名权重命中的顶点数选最佳网格：返回 (best, count)。

    权重组名一个都不存在的网格跳过；同分时保留先遍历到的（严格 > 更新）。
    """
    best, n_best = None, -1
    for m in meshes:
        idx = weight_index_set(m, names)
        if not idx:
            continue
        cnt = count_weighted(m.data, idx)
        if cnt > n_best:
            best, n_best = m, cnt
    return best, n_best


def vertex_weight_dict(v, groups, min_weight=0.0, ndigits=None):
    """单顶点权重字典 {组名: 权重}（严格 > min_weight，可选四舍五入）。

    groups 可为 {index: name} 映射，或可直接按 index 下标的 vertex_groups 集合。
    """
    out = {}
    for g in v.groups:
        if g.weight <= min_weight:
            continue
        gx = groups[g.group]
        nm = gx.name if hasattr(gx, "name") else gx
        w = round(g.weight, ndigits) if ndigits is not None else g.weight
        out[nm] = w
    return out



def ensure_group(ob, name):
    """取名为 name 的顶点组；不存在才新建（查同建的唯一实现）。"""
    return ob.vertex_groups.get(name) or ob.vertex_groups.new(name=name)


def group_name_map(ob):
    """顶点组 index → name 映射（同名多组时按遍历后写覆盖）。"""
    return {g.index: g.name for g in ob.vertex_groups}


def group_index_map(ob):
    """顶点组 name → index 映射（同名多组时按遍历后写覆盖）。"""
    return {g.name: g.index for g in ob.vertex_groups}
