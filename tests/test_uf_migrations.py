# -*- coding: utf-8 -*-
"""B2 迁移的等价帧：每迁一族，就把「迁移前那段内联并查集」冻结成参考实现，
对新实现做随机图 + 特殊夹具差分。

判据分两档，别混：
- 计数/大小（mesh_health）→ 必须**逐位相同**
- 分组边键（mesh_hygiene / hair_cloth_ref）→ 只要求**同一划分**；代表元编号
  新旧互不可比（旧=顶点下标，新=体积降序标签），比编号本身就是错的。
"""
import itertools
import random
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from core.topo import components, components_map


# ---------------- 迁移前实现的冻结副本（原样抄自迁移前代码，别"顺手优化"）
def legacy_roots(nv, edges, root_of):
    """`root_of`：'b' = par[rb]=ra（mesh_health 写法）/'a' = par[ra]=rb（hygiene/hair 写法）。"""
    par = list(range(nv))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            if root_of == "b":
                par[rb] = ra
            else:
                par[ra] = rb
    return [find(i) for i in range(nv)]


def partition(roots):
    groups = {}
    for i, r in enumerate(roots):
        groups.setdefault(r, []).append(i)
    return frozenset(frozenset(g) for g in groups.values())


class Edge:
    def __init__(self, a, b):
        self.vertices = (a, b)


class Mesh:
    """只带 `_shells(me)` / 旧 find 需要的最小件：len(vertices)、edges。"""

    def __init__(self, nv, edges):
        self.vertices = [object()] * nv
        self.edges = [Edge(a, b) for a, b in edges]


def cases():
    fixtures = [
        (0, []), (1, []), (3, []), (4, [(0, 0), (1, 1)]),
        (5, [(0, 1), (1, 2), (2, 0), (3, 4)]),
        (7, [(5, 6)]),
        (10, [(i, i + 1) for i in range(9)]),
        (6, [(0, 1), (1, 0), (2, 3), (3, 2), (4, 4)]),
    ]
    yield from fixtures
    for seed in range(180):
        rnd = random.Random(seed)
        nv = rnd.randint(0, 40)
        edges = [(rnd.randrange(nv), rnd.randrange(nv))
                 for _ in range(rnd.randint(0, nv * 2))] if nv else []
        yield nv, edges


def test_mesh_health_counts_and_sizes():
    """旧：roots 计数 / roots.values()；新：components → len(sizes) / sizes。"""
    for nv, edges in cases():
        old = legacy_roots(nv, edges, "b")
        counts, sizes = {}, []
        for r in old:
            counts[r] = counts.get(r, 0) + 1
        sizes = sorted(counts.values())
        labels, new_sizes = components(nv, edges)
        assert len(new_sizes) == len(counts), (nv, edges)
        assert sorted(int(x) for x in new_sizes) == sizes, (nv, edges)
        assert len(set(labels.tolist())) == len(counts)


def test_mesh_hygiene_partition():
    """_shells 只当分组键：要求同一划分，不比编号。"""
    for nv, edges in cases():
        old = legacy_roots(nv, edges, "a")
        labels, _ = components(nv, edges)
        assert partition(old) == partition(labels.tolist()), (nv, edges)


def test_hair_cloth_ref_partition():
    """pick_tip / cloth pin：comps 只按「哪些顶点在一块」用。"""
    for nv, edges in cases():
        if nv == 0:
            continue
        old = legacy_roots(nv, edges, "a")
        comps = components_map(nv, edges)
        flat = {}
        for rep, idxs in comps.items():
            for i in idxs:
                flat[i] = rep
        assert partition(old) == partition([flat[i] for i in range(nv)]), (nv, edges)
        assert len(comps) == len(set(old))


def test_big_component_threshold_same():
    """pick_tip 的 ≥200 顶点过滤：大碎片集合必须同集合。"""
    for nv, edges in cases():
        if nv == 0:
            continue
        old = legacy_roots(nv, edges, "a")
        old_comps = {}
        for i, r in enumerate(old):
            old_comps.setdefault(r, []).append(i)
        new_comps = components_map(nv, edges)
        old_big = {frozenset(v) for v in old_comps.values() if len(v) >= 5}
        new_big = {frozenset(v) for v in new_comps.values() if len(v) >= 5}
        assert old_big == new_big, (nv, edges)
