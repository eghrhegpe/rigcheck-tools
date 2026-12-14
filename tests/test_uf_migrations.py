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


# ---------------- B2-4（1/3）：component_audit / dojo / coverage_lian
def legacy_component_audit(n, edges):
    parent = list(range(n))
    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for a, b in edges:
        ra, rb = find(int(a)), find(int(b))
        if ra != rb:
            parent[rb] = ra
    return [find(i) for i in range(n)]


def legacy_count_shells(V, F):
    parent = {}
    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    keys = [tuple(np.round(V[i], 4).tolist()) for i in range(len(V))]
    for t in F:
        for x, y in ((t[0], t[1]), (t[1], t[2])):
            a, b = keys[int(x)], keys[int(y)]
            ra, rb = find(a), find(b)
            if ra != rb:
                parent[rb] = ra
    return len({find(keys[int(t[0])]) for t in F}) if len(F) else 0


def test_component_audit_partition_and_sizes():
    """标签从「顶点下标根」换成体积降序编号：比划分 + 每壳计数多重集（消费者只做 np.unique）。"""
    import component_audit as ca
    for nv, edges in cases():
        old = legacy_component_audit(nv, edges)
        new = ca.components(nv, edges).tolist()
        assert len(new) == nv
        assert partition(new) == partition(old), (nv, edges)
        from collections import Counter
        assert sorted(Counter(new).values()) == sorted(Counter(old).values())


def test_dojo_count_shells_quantized():
    """量化到 1e-4 的坐标键：计数必须与旧实现逐例相同（含恰好落在舍入边界的坐标）。"""
    import dojo
    rnd = random.Random(7)
    for _ in range(60):
        nv = rnd.randint(3, 30)
        xs = [rnd.choice([0.0, 0.00004, 0.00005, 0.00006, 0.0001, 0.00014]) for _ in range(nv)]
        V = np.array([[x, 0.0, 0.0] for x in xs])
        F = [[rnd.randrange(nv) for _ in range(3)] for _ in range(rnd.randint(0, 20))]
        assert dojo.count_shells(V, F) == legacy_count_shells(V, F), (nv, xs, F)


def test_coverage_lian_shell_partition():
    """发丝壳：键只做分组（n/大壳数/片内占比），比划分即可。"""
    from core.topo import components_map
    for nv, edges in cases():
        m = components_map(nv, edges)
        got = {}
        for k, vs in m.items():
            for v in vs:
                got[v] = k
        assert len(got) == nv
        assert partition([got[i] for i in range(nv)]) == partition(legacy_roots(nv, edges, "a"))


# ---------------- B2-4（2/3）：forensics / domain / seam_zones
def test_forensics_shells_partition_and_count():
    """壳标签从 np.unique(root) 换成体积降序：划分/壳数/dtype 必须一致。"""
    import deform_edge_forensics as fx
    for nv, edges in cases():
        if nv == 0:
            continue
        old = legacy_roots(nv, edges, "b")
        new = fx.shells_of(nv, np.array(edges, dtype=np.int64)).tolist()
        assert len(new) == nv and all(isinstance(x, int) for x in new)
        assert partition(new) == partition(old)
        assert max(new) + 1 == len(set(new)), (nv, new)      # 标签紧致 0..k-1
        assert max(new) + 1 == len(set(old))                 # 壳数（消费者用它算 shells）


class _V:
    def __init__(self, i):
        self.index = i


class _E:
    def __init__(self, a, b):
        self.vertices = (a, b)


class _Mesh:
    def __init__(self, nv, edges):
        self.vertices = [_V(i) for i in range(nv)]
        self.edges = [_E(a, b) for a, b in edges]


def test_domain_components_partition():
    from core.domain import components
    for nv, edges in cases():
        comps = components(_Mesh(nv, edges))
        got = {}
        for k, vs in comps.items():
            assert vs == sorted(vs)
            for v in vs:
                got[v] = k
        assert len(got) == nv
        assert partition([got[i] for i in range(nv)]) == partition(legacy_roots(nv, edges, "b"))


def legacy_main_component(P, F):
    par = list(range(len(P)))
    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    for f in F:
        for a, b in ((f[0], f[1]), (f[1], f[2])):
            ra, rb = find(int(a)), find(int(b))
            if ra != rb:
                par[rb] = ra
    cnt = {}
    for i in range(len(P)):
        cnt[find(i)] = cnt.get(find(i), 0) + 1
    main = max(cnt, key=cnt.get)
    keep = np.array([find(int(f[0])) == main for f in F])
    return np.asarray(F)[keep], int(keep.sum())


def test_seam_zones_main_component_faceshared():
    """面共享顶点：保留面集合必须逐位相同；并列壳按顶点下标升序取第一支。"""
    from seam.seam_zones import _main_component
    rnd = random.Random(11)
    for _ in range(60):
        nv = rnd.randint(3, 24)
        F = [[rnd.randrange(nv) for _ in range(3)] for _ in range(rnd.randint(1, 14))]
        P = np.zeros((nv, 3))
        old_f, old_n = legacy_main_component(P, F)
        new_f, _mv, new_n, nall = _main_component(P, F)
        assert new_n == old_n == len(old_f)
        assert np.array_equal(np.asarray(new_f), old_f), (F, old_f.tolist(), np.asarray(new_f).tolist())


# ---------------- B2-4（3/3）：bindlab（焊后顶点空间）
def legacy_weld_shells(co, edges):
    q = np.round(co / 1e-5).astype(np.int64)
    _u, _i, inv_p = np.unique(q, axis=0, return_index=True, return_inverse=True)
    inv_p = inv_p.reshape(-1)
    n_all, n_u = len(co), (int(inv_p.max()) + 1 if len(co) else 0)
    par = np.arange(max(n_u, 1), dtype=np.int32)

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for a, b in edges:
        x, y = int(inv_p[a]), int(inv_p[b])
        ra, rb = find(x), find(y)
        if ra != rb:
            par[ra] = rb
    roots_u = np.array([find(i) for i in range(n_u)], dtype=np.int32) if n_u \
        else np.zeros(0, np.int32)
    sizes_u = np.bincount(roots_u, minlength=max(n_u, 1))
    roots = roots_u[inv_p] if n_u else np.zeros(n_all, np.int32)
    sizes = sizes_u[roots] if n_u else np.zeros(n_all, np.int32)
    return roots, sizes, inv_p


def new_weld_shells(co, edges):
    """与 bindlab `bone_coverage` 中「焊后求壳」段等价（该段逻辑同步抄这里）。"""
    from core.topo import components
    q = np.round(co / 1e-5).astype(np.int64)
    _u, _i, inv_p = np.unique(q, axis=0, return_index=True, return_inverse=True)
    inv_p = inv_p.reshape(-1)
    n_all, n_u = len(co), (int(inv_p.max()) + 1 if len(co) else 0)
    wed = [(int(inv_p[a]), int(inv_p[b])) for a, b in edges]
    labels_u, sizes_u = components(n_u, wed) if n_u else (np.zeros(0, np.int64),
                                                          np.zeros(0, np.int64))
    roots_u = labels_u.astype(np.int32)
    sizes_u = np.asarray(sizes_u, dtype=np.int64)
    roots = roots_u[inv_p] if n_u else np.zeros(n_all, np.int32)
    sizes = sizes_u[roots] if n_u else np.zeros(n_all, np.int64)
    return roots, sizes, inv_p


def test_bindlab_weld_shell_pipeline():
    """焊后壳：划分一致；每顶点 sizes 逐位相同；big_min 判定的 in_big 掩码一致。"""
    rnd = random.Random(13)
    for _ in range(50):
        n = rnd.randint(0, 24)
        co = np.array([[rnd.choice([0.0, 0.000004, 0.000006, 0.00001, 0.00002]),
                        rnd.choice([0.0, 0.00001]), 0.0] for _ in range(n)], dtype=float)
        edges = [(rnd.randrange(n), rnd.randrange(n))
                 for _ in range(rnd.randint(0, 3 * n))] if n else []
        ro, so, inv = legacy_weld_shells(co, edges)
        rn, sn, _ = new_weld_shells(co, edges)
        assert rn.dtype == np.int32 and sn.dtype == np.int64
        assert partition(ro.tolist()) == partition(rn.tolist())
        assert so.tolist() == sn.tolist()
        big_min = max(200, int(0.01 * n))
        assert (so >= big_min).tolist() == (sn >= big_min).tolist()


def test_bindlab_source_guards():
    """bindlab 要 blender 才能 import：退一步钉源码，内联并查集不许回潮。"""
    src = (HERE / "bindlab.py").read_text(encoding="utf-8")
    assert "while par[x]" not in src
    assert "from core.topo import components as _components" in src


# ---------------- B2-6 试点：uv_seam_metrics.chart_id（面空间 + UV 判据）
def legacy_chart_id(F, UV, UVp, E, e2f):
    """迁移前原样：par 在面数组上，共享边两端 UV 全等则并面。"""
    n = len(F)
    par = list(range(n))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[rb] = ra

    corner = []
    for fi, f in enumerate(F):
        corner.append({int(v): k for k, v in enumerate(f)})
    eps = 1e-9
    for ei, (a, b) in enumerate(E):
        fs = e2f[ei]
        if len(fs) != 2:
            continue
        f0, f1 = fs
        k0a, k0b = corner[f0][int(a)], corner[f0][int(b)]
        k1a, k1b = corner[f1][int(a)], corner[f1][int(b)]
        same = (np.allclose(UVp[UV[f0, k0a]], UVp[UV[f1, k1a]], atol=eps)
                and np.allclose(UVp[UV[f0, k0b]], UVp[UV[f1, k1b]], atol=eps))
        if same:
            union(f0, f1)
    roots = {}
    out = np.zeros(n, int)
    for fi in range(n):
        r = find(fi)
        if r not in roots:
            roots[r] = len(roots)
        out[fi] = roots[r]
    return out


def _uv_chart_case(seed):
    rnd = random.Random(seed)
    nv = rnd.randint(3, 8)
    F = [[rnd.randrange(nv) for _ in range(3)] for _ in range(rnd.randint(0, 24))]
    # UV 索引：每个角随机指到少数几个 UV 坐标，制造「同边两侧 UV 等/不等」两态
    K = 6
    UV = np.array([[rnd.randrange(K) for _ in range(3)] for _ in F], dtype=int) \
        if F else np.zeros((0, 3), dtype=int)
    UVp = np.array([[i * 0.5, (i % 3) * 0.25] for i in range(K)], dtype=float)
    return F, UV, UVp


def test_uv_chart_id_exact_ids_and_consumer():
    """输出必须**逐位相同**（片号=fi 升序首见），nchart/色相索引才不漂。"""
    import uv.uv_seam_metrics as M
    for seed in range(80):
        F, UV, UVp = _uv_chart_case(seed)
        if not F:
            continue
        E, e2f = M.build_edges(F)
        old = legacy_chart_id(F, UV, UVp, E, e2f)
        new = M.chart_id(F, UV, UVp, E, e2f)
        assert np.array_equal(old, new), (seed, old.tolist(), new.tolist())
        assert int(new.max()) + 1 == int(old.max()) + 1        # nchart


def test_uv_chart_id_invariants():
    """同一条共享边上两侧 UV 全等 ⇒ 两个面必须同片；不同片的面必有 UV 不等隔开。"""
    import uv.uv_seam_metrics as M
    for seed in range(40):
        F, UV, UVp = _uv_chart_case(seed)
        if not F:
            continue
        E, e2f = M.build_edges(F)
        out = M.chart_id(F, UV, UVp, E, e2f)
        corner = [{int(v): k for k, v in enumerate(f)} for f in F]
        eps = 1e-9
        for ei, (a, b) in enumerate(E):
            fs = e2f[ei]
            if len(fs) != 2:
                continue
            f0, f1 = fs
            same = (np.allclose(UVp[UV[f0, corner[f0][int(a)]]], UVp[UV[f1, corner[f1][int(a)]]], atol=eps)
                    and np.allclose(UVp[UV[f0, corner[f0][int(b)]]], UVp[UV[f1, corner[f1][int(b)]]], atol=eps))
            if same:
                assert out[f0] == out[f1], (seed, ei)


def test_uv_chart_id_seam_fixture():
    """手工夹具：两三角共享边；UV 一致→同片，把一角改成别的 UV→分两片。"""
    import uv.uv_seam_metrics as M
    F = [[0, 1, 2], [0, 2, 3]]
    UVp = np.array([[0.0, 0.0], [1.0, 0.0], [0.0, 1.0], [9.0, 9.0]])
    UV = np.array([[0, 1, 2], [0, 2, 3]])
    E, e2f = M.build_edges(F)
    out = M.chart_id(F, UV, UVp, E, e2f)
    assert out.tolist() == [0, 0], out.tolist()
    UV2 = np.array([[0, 1, 2], [0, 3, 3]])       # 面1 的两个角都换了 UV 坐标
    out2 = M.chart_id(F, UV2, UVp, E, e2f)
    assert out2.tolist() == [0, 1], out2.tolist()


GOLDEN_OBJ = "baselines/src_snap/matsuri_school4_src.obj"
# 输入身份钉住：资产换了要显式改这行，而不是让「输入变了」伪装成「迁移回归」
GOLDEN_SHA256 = "3ed7740518e9eafba19941d16a702188adfc8b3d65e26f59782588759798fa23"


def test_uv_chart_id_real_mesh_golden():
    """真实件（49,895 面 / 75,790 边 / 411 片）：整数组逐位相同 + dtype/shape/非负。"""
    import hashlib
    import uv.uv_seam_metrics as M
    p = HERE / GOLDEN_OBJ
    if not p.is_file():
        print("skip: 基线 obj 不在")
        return
    assert hashlib.sha256(p.read_bytes()).hexdigest() == GOLDEN_SHA256, \
        "基线资产变了：先确认 golden 再更新 GOLDEN_SHA256"
    P, F, UVi, UVc = M.load_obj(str(p))
    E, e2f = M.build_edges(F)
    old = legacy_chart_id(F, UVi, UVc, E, e2f)
    new = M.chart_id(F, UVi, UVc, E, e2f)
    assert len(F) > 1000 and int(old.max()) + 1 > 100
    assert old.dtype == new.dtype and old.shape == new.shape == (len(F),)
    assert (new >= 0).all()
    assert np.array_equal(old, new)

# ================= B2-6 第二站：uv_topology.face_shells（面空间 / 共享边）
# 语义：节点=面，判据=共享边（任意重数全并）；输出顺序 (-len(块), min(块)) 是旧契约，
# 因为 uv_verdict.read_part 直接把 shell_detail[0] 当主壳。冻结副本必须是「迁移前那段
# 内联并查集」的原文，不要顺手改进（它就是要用来抓回归的）。
def legacy_uv_face_shells(vi, ef):
    """冻结：uv_topology.face_shells 迁移前实现（f[0] union 其余面 + 按 fi 建桶）。"""
    nf = len(vi)
    par = list(range(nf))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for fs in ef.values():
        r0 = find(fs[0])
        for j in fs[1:]:
            rj = find(j)
            if rj != r0:
                par[rj] = r0
                r0 = find(r0)
    buckets = {}
    for fi in range(nf):
        buckets.setdefault(find(fi), []).append(fi)
    return sorted(buckets.values(), key=len, reverse=True)


def uv_edge_table(vi):
    """与 uv_topology.edge_table 同形态的确定性边表（测试自带，不依赖被测模块）。"""
    ef = {}
    for fi in range(len(vi)):
        a, b, c = int(vi[fi, 0]), int(vi[fi, 1]), int(vi[fi, 2])
        for e in ((a, b), (b, c), (c, a)):
            k = (e[0], e[1]) if e[0] < e[1] else (e[1], e[0])
            ef.setdefault(k, []).append(fi)
    return ef


def uv_mesh_cases(n=160):
    rng = random.Random(20261214)
    for _ in range(n):
        nv = rng.randint(1, 10)
        nf = rng.randint(0, 14)
        vi = np.array([[rng.randrange(nv) for _ in range(3)] for _ in range(nf)], dtype=np.int64)
        yield vi.reshape(nf, 3)


def test_face_shells_random_bitwise():
    """随机网格（含退化面 / 非流形边 / 孤立面）：逐块、逐成员顺序相同。"""
    import uv.uv_topology as UT
    for vi in uv_mesh_cases():
        ef = uv_edge_table(vi)
        old = legacy_uv_face_shells(vi, ef)
        new = UT.face_shells(vi, ef)
        assert old == new, (vi.tolist(), old, new)


def test_face_shells_ef_insertion_order_is_contract():
    """ef 的键插入顺序被消费者间接依赖过：打乱后新旧都必须不变（永久回归）。"""
    import uv.uv_topology as UT
    rng = random.Random(7)
    for vi in uv_mesh_cases(80):
        ef = uv_edge_table(vi)
        base_old = legacy_uv_face_shells(vi, ef)
        for _ in range(3):
            keys = list(ef.keys())
            rng.shuffle(keys)
            sc = {k: ef[k] for k in keys}
            assert legacy_uv_face_shells(vi, sc) == base_old
            assert UT.face_shells(vi, sc) == base_old


def test_face_shells_boundaries():
    """空网格 / 空 ef / 重复面下标 / 空桶 / 越界：异常类型与输出都要同旧实现。"""
    import uv.uv_topology as UT
    empty = np.zeros((0, 3), dtype=np.int64)
    assert legacy_uv_face_shells(empty, {}) == UT.face_shells(empty, {}) == []
    vi3 = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4]], dtype=np.int64)
    assert UT.face_shells(vi3, {}) == [[0], [1], [2]]          # 孤立面
    dup = {(0, 1): [0, 0, 2], (1, 2): [1]}
    assert legacy_uv_face_shells(vi3, dup) == UT.face_shells(vi3, dup) == [[0, 2], [1]]
    for bad in ({(0, 1): [], (1, 2): [0, 1]}, {(0, 1): [0, 7]}):
        for fn in (legacy_uv_face_shells, UT.face_shells):
            try:
                fn(vi3, bad)
            except IndexError:
                pass
            else:
                raise AssertionError(f"{fn.__name__} 未抛 IndexError：{bad}")
    # 负下标属未定义输入（旧实现会静默别名到 nf-1），不作为契约断言 —— 见台账 notes


def test_face_shells_nonmanifold_and_invariants():
    """三面共边 → 同壳；只共享顶点 → 异壳（共享顶点不是判据）。"""
    import uv.uv_topology as UT
    fan = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4]], dtype=np.int64)
    out = UT.face_shells(fan, uv_edge_table(fan))
    assert [len(g) for g in out] == [3], out
    corner = np.array([[0, 1, 2], [2, 3, 4]], dtype=np.int64)
    out2 = UT.face_shells(corner, uv_edge_table(corner))
    assert [len(g) for g in out2] == [1, 1], out2


def test_face_shells_output_contract():
    """顺序 = (-len, 首面下标)；块内成员升序 —— 消费者用 shells[0] 当主壳。"""
    import uv.uv_topology as UT
    for vi in uv_mesh_cases(60):
        out = UT.face_shells(vi, uv_edge_table(vi))
        assert out == sorted(out, key=lambda g: (-len(g), g[0]))
        assert all(g == sorted(g) for g in out)


def test_face_shells_real_mesh_golden():
    """真实件（49,895 面 / 62 壳 / 前五 [11871,7400,5487,3817,2812]）：完整输出逐位相同。"""
    import hashlib
    import uv.uv_seam_metrics as M
    import uv.uv_topology as UT
    p = HERE / GOLDEN_OBJ
    if not p.is_file():
        print("skip: 基线 obj 不在")
        return
    assert hashlib.sha256(p.read_bytes()).hexdigest() == GOLDEN_SHA256, \
        "基线资产变了：先确认 golden 再更新 GOLDEN_SHA256"
    _P, F, _UVi, _UVc = M.load_obj(str(p))
    vi = np.array(F, dtype=np.int64).reshape(len(F), 3)
    ef = uv_edge_table(vi)
    old = legacy_uv_face_shells(vi, ef)
    new = UT.face_shells(vi, ef)
    assert len(vi) == 49895 and len(old) == 62, (len(vi), len(old))
    assert [len(g) for g in old[:5]] == [11871, 7400, 5487, 3817, 2812]
    assert old == new
    # ef 打乱后仍然逐位相同（旧契约特征，不是 edge_table 的巧合）
    keys = list(ef.keys())
    random.Random(11).shuffle(keys)
    sc = {k: ef[k] for k in keys}
    assert UT.face_shells(vi, sc) == old


# ================= B2-6 第三站：uv_area_budget 的壳段与岛段
# 一个文件里两种关系、两种契约强度：
#   壳段 shell_of_vertices —— 顶点空间 / 面共享顶点；壳号=首见序，跨版本硬契约（对存量 JSON）
#   岛段 face_uv_islands   —— uv-corner / (焊后 id, round4 uv)；只进 set/计数，划分正确即可
# 冻结副本自带 _LegacyUF，不依赖被测模块内是否还留着那个类。
class _LegacyUF:
    def __init__(self):
        self.p = []

    def new(self):
        self.p.append(len(self.p))
        return len(self.p) - 1

    def find(self, a):
        while self.p[a] != a:
            self.p[a] = self.p[self.p[a]]
            a = self.p[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def legacy_shell_of_vertices(faces, remap):
    """冻结：uv_area_budget.shell_of_vertices 迁移前实现。"""
    uf = _LegacyUF()
    vmap = {}

    def shell_of(v1b):
        if v1b not in vmap:
            vmap[v1b] = uf.new()
        return vmap[v1b]

    for vi, _ti in faces:
        base = remap.get(vi[0], vi[0])
        for v in vi[1:]:
            b = remap.get(v, v)
            a_id, b_id = shell_of(base), shell_of(b)
            if a_id != b_id:
                uf.union(a_id, b_id)
    root_new = {}
    for v1b, sid in list(vmap.items()):
        r = uf.find(sid)
        if r not in root_new:
            root_new[r] = len(root_new)
        vmap[v1b] = root_new[r]
    return vmap, len(root_new)


def legacy_face_uv_islands(faces, vts, n_v, n_vt, remap):
    """冻结：main() 里那段内联岛并查集（迁移前实现）。"""
    def norm(i, n):
        return i - 1 if i > 0 else n + i

    loop_uf = _LegacyUF()
    loop_key = {}
    face_meta = {}
    for k, (vi, ti) in enumerate(faces):
        if len(ti) < 3 or any(t is None for t in ti):
            continue
        ids, keys = [], []
        for v, t in zip(vi, ti):
            v0 = norm(v, n_v)
            t0 = norm(t, n_vt)
            coord = (round(vts[t0][0], 4), round(vts[t0][1], 4)) if 0 <= t0 < n_vt else None
            wk = remap.get(v0 + 1, v0 + 1)
            ids.append(loop_uf.new())
            keys.append((wk, coord))
        for i in range(len(ids)):
            loop_uf.union(ids[i], ids[(i + 1) % len(ids)])
        for i, k2 in enumerate(keys):
            if k2 in loop_key:
                loop_uf.union(loop_key[k2], ids[i])
            else:
                loop_key[k2] = ids[i]
        face_meta[k] = ids[0]
    isl_lab = {}
    for loop_id in face_meta.values():
        r = loop_uf.find(loop_id)
        if r not in isl_lab:
            isl_lab[r] = len(isl_lab)
    return {k: isl_lab[loop_uf.find(loop_id)] for k, loop_id in face_meta.items()}


def uv_ab_cases(n=120):
    """随机 (faces, vts, n_v, n_vt, remap)：含 None vt、越界 vt、负索引、焊后折叠。"""
    rnd = random.Random(20261215)
    for _ in range(n):
        nv = rnd.randint(1, 8)
        nvt = rnd.randint(0, 8)
        vts = [(round(rnd.random(), 3), round(rnd.random(), 3)) for _ in range(nvt)]
        faces = []
        for _ in range(rnd.randint(0, 10)):
            k = rnd.choice([3, 3, 3, 4])
            if rnd.random() < 0.15:
                vi = [-rnd.randint(1, nv) for _ in range(k)]          # OBJ 负索引
            else:
                vi = [rnd.randint(1, nv) for _ in range(k)]
            ti = [None if rnd.random() < 0.15 else rnd.randint(0, nvt + 1) for _ in range(k)]
            faces.append((vi, ti))
        remap = {}
        for i in range(1, nv + 1):
            remap[i] = rnd.randint(1, i)                              # 只向小号折叠 = 焊接
        yield faces, vts, nv, nvt, remap


def test_uv_area_budget_shells_random_bitwise():
    """壳段：vmap 字典与壳数都要逐位相同（壳号=首见序，换序会挂错存量的颜色）。"""
    import uv.uv_area_budget as AB
    for faces, _vts, _nv, _nvt, remap in uv_ab_cases():
        old = legacy_shell_of_vertices(faces, remap)
        new = AB.shell_of_vertices(faces, remap)
        assert old == new, (faces, old, new)


def test_uv_area_budget_islands_random_bitwise():
    """岛段：面→岛号与岛数逐位相同（划分正确即可，但这里连编号也复刻了）。"""
    import uv.uv_area_budget as AB
    for faces, vts, nv, nvt, remap in uv_ab_cases():
        old = legacy_face_uv_islands(faces, vts, nv, nvt, remap)
        new = AB.face_uv_islands(faces, vts, nv, nvt, remap)
        assert old == new, (faces, vts, old, new)


def test_uv_area_budget_boundaries():
    """空网格 / 全无 vt / 未引用顶点 / 只共享顶点 —— 与旧实现逐位一致。"""
    import uv.uv_area_budget as AB
    assert AB.shell_of_vertices([], {}) == legacy_shell_of_vertices([], {}) == ({}, 0)
    assert AB.face_uv_islands([], [], 3, 0, {}) == {}
    # 全部 vt=None：旧实现一个面都不收 → 空岛表
    none_vt = [([1, 2, 3], [None, None, None])]
    assert AB.face_uv_islands(none_vt, [(0.0, 0.0)], 3, 1, {}) == legacy_face_uv_islands(
        none_vt, [(0.0, 0.0)], 3, 1, {}) == {}
    # 未引用顶点：不进 vmap（否则会多出空壳）
    one = [([1, 2, 3], [1, 2, 3])]
    vmap, n = AB.shell_of_vertices(one, {4: 4, 5: 5})
    assert n == 1 and set(vmap) == {1, 2, 3}, (vmap, n)
    # 两面只共享一个顶点 → 面共享顶点口径下是 1 壳（边连通会给 2）
    corner = [([1, 2, 3], [1, 2, 3]), ([3, 4, 5], [3, 4, 5])]
    assert AB.shell_of_vertices(corner, {})[1] == 1
    assert legacy_shell_of_vertices(corner, {})[1] == 1


def test_uv_area_budget_real_mesh_bitwise():
    """真实件：壳段 41 壳 / 岛段 408 岛，vmap 与面→岛表都要与冻结实现完全相同。"""
    import hashlib
    import rigcheck_util
    import uv.uv_area_budget as AB
    p = HERE / GOLDEN_OBJ
    if not p.is_file():
        print("skip: 基线 obj 不在")
        return
    assert hashlib.sha256(p.read_bytes()).hexdigest() == GOLDEN_SHA256, \
        "基线资产变了：先确认 golden 再更新 GOLDEN_SHA256"
    _verts, vts, faces = AB.parse_obj(str(p))
    n_v, _coords, _fs, remap, _nw = rigcheck_util.load_obj_faces(str(p))
    n_vt = len(vts)

    old_vmap, old_n = legacy_shell_of_vertices(faces, remap)
    new_vmap, new_n = AB.shell_of_vertices(faces, remap)
    assert old_n == new_n == 41, (old_n, new_n)
    assert old_vmap == new_vmap

    old_isl = legacy_face_uv_islands(faces, vts, n_v, n_vt, remap)
    new_isl = AB.face_uv_islands(faces, vts, n_v, n_vt, remap)
    assert len(set(new_isl.values())) == 408, len(set(new_isl.values()))
    assert old_isl == new_isl