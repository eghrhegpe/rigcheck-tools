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


# ---------------- B2-2：面共享顶点口径（OBJ/bmesh 面，不是 me.edges）
def face_cases():
    for seed in range(120):
        rnd = random.Random(seed + 1000)
        nv = rnd.randint(3, 30)
        F = []
        for _ in range(rnd.randint(1, 20)):
            k = rnd.choice((3, 3, 4))
            F.append([rnd.randrange(nv) for _ in range(k)])
        yield nv, F


def face_edges(F):
    return [(ids[0], ids[i]) for ids in F for i in range(1, len(ids))]


def legacy_face_shells(nv, F, root_of="a"):
    """冻结：head_align_apply.shells_of / repack 的面内 union（f[0] 与其余逐个并）。"""
    par = list(range(nv))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for ids in F:
        for i in range(1, len(ids)):
            a, b = find(ids[0]), find(ids[i])
            if a != b:
                if root_of == "a":
                    par[a] = b
                else:
                    par[b] = a
    return [find(i) for i in range(nv)]


def test_head_shells_order_is_stable():
    """shells_of 返回壳列表，顺序被 skin_idx 直接索引：必须逐位同序同内容。"""
    for nv, F in face_cases():
        old = legacy_face_shells(nv, F, "a")
        old_groups = {}
        for i, r in enumerate(old):
            old_groups.setdefault(r, []).append(i)
        old_list = sorted(old_groups.values(), key=lambda v: -len(v))
        labels, _ = components(nv, face_edges(F))
        new_groups = {}
        for i, lab in enumerate(labels.tolist()):
            new_groups.setdefault(lab, []).append(i)
        new_list = sorted(new_groups.values(), key=lambda v: -len(v))
        assert old_list == new_list, (nv, F)


def test_repack_face_partition():
    """repack：每个 face 归到哪个壳。壳的编号顺序不影响结果（下游按几何距离配 part）。"""
    for nv, F in face_cases():
        old = legacy_face_shells(nv, F, "b")
        old_comps = {}
        for fi, ids in enumerate(F):
            old_comps.setdefault(old[ids[0]], []).append(fi)
        labels, _ = components(nv, face_edges(F))
        new_comps = {}
        for fi, ids in enumerate(F):
            new_comps.setdefault(int(labels[ids[0]]), []).append(fi)
        assert {frozenset(v) for v in old_comps.values()} == \
               {frozenset(v) for v in new_comps.values()}, (nv, F)


def test_crop_shell_size_choice():
    """part_join 裁剪选壳：按「顶点数最接近 --crop-shell-n」挑。

    编号换了没法比壳 id，比的是**选出来的大小**；并列时谁被选中由遍历顺序定，
    所以只要求「与目标的距离」相同（这正是选壳的语义）。
    """
    for target in (3, 7, 12, 25):
        for nv, F in face_cases():
            old = legacy_face_shells(nv, F, "b")
            old_sizes = {}
            for r in old:
                old_sizes[r] = old_sizes.get(r, 0) + 1
            old_val = old_sizes[min(old_sizes, key=lambda r: abs(old_sizes[r] - target))]
            labels, sizes = components(nv, face_edges(F))
            sizes = [int(x) for x in sizes]
            new_val = sizes[min(range(len(sizes)), key=lambda i: abs(sizes[i] - target))] \
                if sizes else 0
            assert abs(old_val - target) == abs(new_val - target), \
                (nv, F, target, old_val, new_val)


# ---------------- B2-3（weight 2 + skirt 1）：ra→rb 反向族
def test_weight_ops_islands_partition_and_order():
    """`islands` 的键换成了体积降序标签（旧=顶点下标），只比划分；组内下标必须升序。"""
    import weight.weight_ops as wo
    for nv, edges in cases():
        isl = wo.islands(nv, edges)
        got = {}
        for k, vs in isl.items():
            assert vs == sorted(vs), (nv, k, vs)
            for v in vs:
                got[v] = k
        assert len(got) == nv
        old = legacy_roots(nv, edges, "a")
        assert partition([got[i] for i in range(nv)]) == partition(old), (nv, edges)


def test_weight_rebind_vertex_islands_partition_and_dtype():
    """`vertex_islands` 的 docstring 说「根 id」，实际消费方只当掩码用；契约钉 dtype/形状 + 划分。"""
    import weight.weight_rebind as wr
    for nv, edges in cases():
        ids = wr.vertex_islands(nv, edges)
        assert ids.shape == (nv,), (nv, ids.shape)
        assert ids.dtype == np.int32, ids.dtype
        assert partition(ids.tolist()) == partition(legacy_roots(nv, edges, "a")), (nv, edges)


def test_skirt_cloth_ref_uses_shared_primitive():
    """bpy 脚本不能 import（无 blender），退一步钉源码：内联并查集不许回潮。"""
    src = (HERE / "skirt" / "skirt_cloth_ref.py").read_text(encoding="utf-8")
    assert "while par[" not in src
    assert "components_map(" in src
