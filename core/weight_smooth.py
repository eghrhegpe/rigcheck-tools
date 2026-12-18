"""权重平滑与回写的共享实现：leg_axis / torso_axis 不再各抄一遍。

`laplacian_smooth` 在部件（`idxs`）内按邻接表 `neighbors` 做 6 次
「自身 0.5 + 邻居均值 0.5」迭代，只保留 `allow` 允许的骨组并归一化到 1；
`rewrite_vertex_weights` 把结果按「先清旧组、再 REPLACE 写回」顺序写进顶点组。
"""


def laplacian_smooth(wmap, idxs, neighbors, allow, iterations=6):
    """就地平滑 `wmap`（{vertex: {group: weight}}）中 `idxs` 的权重，返回同一对象。"""
    idxs = list(idxs)
    bs = set(idxs)
    for _ in range(iterations):
        new = {}
        for i in idxs:
            acc = {}
            cnt = 0
            for j in neighbors[i]:
                if j not in bs:
                    continue
                for gr, w in wmap[j].items():
                    if gr in allow:
                        acc[gr] = acc.get(gr, 0.0) + w
                cnt += 1
            if not cnt:
                continue
            cur = {gr: w for gr, w in wmap[i].items() if gr in allow}
            if not cur:
                continue
            merged = {gr: 0.5 * cur.get(gr, 0.0) + 0.5 * acc.get(gr, 0.0) / cnt
                      for gr in set(acc) | set(cur)}
            t = sum(merged.values()) or 1.0
            new[i] = {gr: w / t for gr, w in merged.items() if w > 1e-4}
        for i, w in new.items():
            wmap[i] = w
    return wmap


def rewrite_vertex_weights(mesh, idxs, wmap):
    """清掉 `idxs` 的旧顶点组并写回 `wmap[i]`；空权重顶点跳过。"""
    for i in idxs:
        if not wmap[i]:
            continue
        for gg in list(mesh.vertices[i].groups):
            mesh.vertex_groups[gg.group].remove([i])
        for gr, ww in wmap[i].items():
            mesh.vertex_groups[gr].add([i], ww, "REPLACE")

def neighbor_blend_weights(W, adj, iterations=1, self_weight=0.5, min_denom=1e-9):
    """对 {vertex: {group: weight}} 做邻接平均迭代（自身 self_weight + 邻居均值）。

    仅平均当前 W 中存在的邻居；每轮归一化（分母 <= min_denom 时保留未归一 acc）。
    wsmooth_band / wsmooth_worst 的平滑核唯一实现。
    """
    W = {vi: dict(wv) for vi, wv in W.items()}
    for _ in range(iterations):
        new = {}
        for vi in W:
            nb = [v for v in adj.get(vi, ()) if v in W]
            acc = {k: self_weight * v for k, v in W[vi].items()}
            if nb:
                share = (1.0 - self_weight) / len(nb)
                for v in nb:
                    for k, w in W[v].items():
                        acc[k] = acc.get(k, 0.0) + share * w
            s = sum(acc.values())
            new[vi] = {k: v / s for k, v in acc.items()} if s > min_denom else acc
        W = new
    return W


def write_vertex_weight_map(mesh, W):
    """先把 W 涉及顶点在所有组上清零，再按 {vertex: {group_index: weight}} 写回。"""
    for vi in W:
        for g in mesh.vertex_groups:
            g.add([vi], 0.0, 'REPLACE')
    for vi, wv in W.items():
        for gi, w in wv.items():
            mesh.vertex_groups[gi].add([vi], w, 'REPLACE')

