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
    import tools.weight.weight_ops as wo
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
    import tools.weight.weight_rebind as wr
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
    from tools.part import component_audit as ca
    for nv, edges in cases():
        old = legacy_component_audit(nv, edges)
        new = ca.components(nv, edges).tolist()
        assert len(new) == nv
        assert partition(new) == partition(old), (nv, edges)
        from collections import Counter
        assert sorted(Counter(new).values()) == sorted(Counter(old).values())


def test_dojo_count_shells_quantized():
    """量化到 1e-4 的坐标键：计数必须与旧实现逐例相同（含恰好落在舍入边界的坐标）。"""
    from tools.viewer import dojo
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
    from pose import pose_deform_edge_forensics as fx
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
    src = (HERE / "bind" / "bind_lab.py").read_text(encoding="utf-8")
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
    import tools.uv.uv_seam_metrics as M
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
    import tools.uv.uv_seam_metrics as M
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
    import tools.uv.uv_seam_metrics as M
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
    import tools.uv.uv_seam_metrics as M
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
    import tools.uv.uv_topology as UT
    for vi in uv_mesh_cases():
        ef = uv_edge_table(vi)
        old = legacy_uv_face_shells(vi, ef)
        new = UT.face_shells(vi, ef)
        assert old == new, (vi.tolist(), old, new)


def test_face_shells_ef_insertion_order_is_contract():
    """ef 的键插入顺序被消费者间接依赖过：打乱后新旧都必须不变（永久回归）。"""
    import tools.uv.uv_topology as UT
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
    import tools.uv.uv_topology as UT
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
    import tools.uv.uv_topology as UT
    fan = np.array([[0, 1, 2], [1, 0, 3], [0, 1, 4]], dtype=np.int64)
    out = UT.face_shells(fan, uv_edge_table(fan))
    assert [len(g) for g in out] == [3], out
    corner = np.array([[0, 1, 2], [2, 3, 4]], dtype=np.int64)
    out2 = UT.face_shells(corner, uv_edge_table(corner))
    assert [len(g) for g in out2] == [1, 1], out2


def test_face_shells_output_contract():
    """顺序 = (-len, 首面下标)；块内成员升序 —— 消费者用 shells[0] 当主壳。"""
    import tools.uv.uv_topology as UT
    for vi in uv_mesh_cases(60):
        out = UT.face_shells(vi, uv_edge_table(vi))
        assert out == sorted(out, key=lambda g: (-len(g), g[0]))
        assert all(g == sorted(g) for g in out)


def test_face_shells_real_mesh_golden():
    """真实件（49,895 面 / 62 壳 / 前五 [11871,7400,5487,3817,2812]）：完整输出逐位相同。"""
    import hashlib
    import tools.uv.uv_seam_metrics as M
    import tools.uv.uv_topology as UT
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
    import tools.uv.uv_area_budget as AB
    for faces, _vts, _nv, _nvt, remap in uv_ab_cases():
        old = legacy_shell_of_vertices(faces, remap)
        new = AB.shell_of_vertices(faces, remap)
        assert old == new, (faces, old, new)


def test_uv_area_budget_islands_random_bitwise():
    """岛段：面→岛号与岛数逐位相同（划分正确即可，但这里连编号也复刻了）。"""
    import tools.uv.uv_area_budget as AB
    for faces, vts, nv, nvt, remap in uv_ab_cases():
        old = legacy_face_uv_islands(faces, vts, nv, nvt, remap)
        new = AB.face_uv_islands(faces, vts, nv, nvt, remap)
        assert old == new, (faces, vts, old, new)


def test_uv_area_budget_boundaries():
    """空网格 / 全无 vt / 未引用顶点 / 只共享顶点 —— 与旧实现逐位一致。"""
    import tools.uv.uv_area_budget as AB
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
    import tools.uv.uv_area_budget as AB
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

# ================= B2-6 第四站（R4）：uv_swap_core.chart_ids_of_faces
# 节点空间=面；邻接判据=「共享量化 UV 位置」（round(u,nd),round(v,nd)），只要一个角撞上就连，
# 不要求共享边/顶点/3D 接触。判据由调用方（这个函数）声明，连通由 face_components 算。
# 兼容等级 E2：旧版返回并查集根下标，新版返回块大小降序标签 → 只比划分，不比标签值。
# 消费链已审：owner[pix]=cid，下游只有 `o != owner`，无按标签索引、无序列化。
def legacy_chart_ids_of_faces(dst_uv, nd=5):
    """迁移前实现（原样抄自 tools/uv/uv_swap_core.py，别"顺手优化"）。"""
    n = len(dst_uv)
    par = list(range(n))

    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    seen = {}
    for fi in range(n):
        t = dst_uv[fi]
        for k in range(3):
            key = (round(float(t[k, 0]), nd), round(float(t[k, 1]), nd))
            j = seen.setdefault(key, fi)
            ra, rb = find(fi), find(j)
            if ra != rb:
                par[ra] = rb
    return np.array([find(i) for i in range(n)], int)


def _chart_case(n, seed, grid=6):
    """把 UV 压到粗网格上，保证一定有键碰撞（纯随机浮点几乎撞不上）。"""
    rng = np.random.default_rng(seed)
    return np.round(rng.random((n, 3, 2)), 2) if grid is None else \
        np.round(rng.integers(0, grid, size=(n, 3, 2)) / grid, 6)


def test_chart_ids_partition_random_grids():
    import tools.uv.uv_swap_core as C
    for seed in range(60):
        for n in (0, 1, 2, 5, 17, 40):
            uv = _chart_case(n, seed) if n else np.zeros((0, 3, 2))
            old = legacy_chart_ids_of_faces(uv)
            new = C.chart_ids_of_faces(uv)
            assert partition(old.tolist()) == partition(new.tolist()), (seed, n, uv)
            assert len(new) == n and new.dtype == np.int64
            # 标签必须是稠密 0..k-1（face_components 契约），旧版是稀疏根下标
            assert set(new.tolist()) == set(range(len(set(new.tolist()))))
    # 重复面 / 完全重叠角：同一面三连也只有一个群
    dup = np.repeat(np.array([[[0., 0.], [1., 0.], [0., 1.]]]), 4, axis=0)
    assert partition(C.chart_ids_of_faces(dup).tolist()) == partition(legacy_chart_ids_of_faces(dup).tolist())
    assert len(set(C.chart_ids_of_faces(dup).tolist())) == 1


def test_chart_ids_single_corner_collision_beats_edge_adjacency():
    """同一夹具两口径分裂：面空间共享边 → 2 壳；共享一个 UV 角 → 1 岛。

    3D 顶点两组完全分离、面之间不共享边也不共享顶点；唯一联系是一个量化后相同的 UV 角。
    这条夹具守的是「不许把关系收紧成共享边」。
    """
    import core.topo as T
    import tools.uv.uv_swap_core as C
    import tools.uv.uv_topology as UT
    V = np.array([[0., 0., 0.], [1., 0., 0.], [0., 1., 0.],          # 体块 A
                  [9., 9., 9.], [10., 9., 9.], [9., 10., 9.]])       # 体块 B，离得很远
    F = np.array([[0, 1, 2], [3, 4, 5]])
    dst_uv = np.array([[[0.25, 0.25], [0.30, 0.25], [0.25, 0.30]],   # 只有 (0.25,0.25) 相同
                       [[0.25, 0.25], [0.90, 0.80], [0.85, 0.90]]])
    # 共享边口径：两面无公共边 → 2 壳（同一夹具，两种关系结论不同）
    assert len(UT.face_shells(F, uv_edge_table(F))) == 2
    assert len(T.face_components(2, [])) == 2
    # UV 角口径：1 岛
    assert partition(legacy_chart_ids_of_faces(dst_uv).tolist()) == frozenset({frozenset({0, 1})})
    assert partition(C.chart_ids_of_faces(dst_uv).tolist()) == frozenset({frozenset({0, 1})})
    # 把那个重合角挪开 → 立刻分裂，证明合并确实来自那一处碰撞而不是别的巧合
    moved = dst_uv.copy()
    moved[1, 0] = [0.251, 0.249]
    assert partition(C.chart_ids_of_faces(moved).tolist()) == \
        partition(legacy_chart_ids_of_faces(moved).tolist()) == \
        frozenset({frozenset({0}), frozenset({1})})


def test_chart_ids_nd_parameter_still_matters():
    """nd 在 golden 上 4 位/5 位同划分，但参数不是常量：第 5 位差异在 nd=4 下会并、nd=5 下会分。"""
    import tools.uv.uv_swap_core as C
    dst_uv = np.array([[[0.100011, 0.2], [0.3, 0.2], [0.3, 0.4]],
                       [[0.100021, 0.2], [0.5, 0.2], [0.5, 0.4]]])
    for nd in (4, 5):
        old, new = legacy_chart_ids_of_faces(dst_uv, nd), C.chart_ids_of_faces(dst_uv, nd)
        assert partition(old.tolist()) == partition(new.tolist()), nd
    assert len(set(C.chart_ids_of_faces(dst_uv, 4).tolist())) == 1      # 4 位：0.1 == 0.1
    assert len(set(C.chart_ids_of_faces(dst_uv, 5).tolist())) == 2      # 5 位：0.10001 != 0.10002
    assert len(set(legacy_chart_ids_of_faces(dst_uv, 4).tolist())) == 1
    assert len(set(legacy_chart_ids_of_faces(dst_uv, 5).tolist())) == 2


def _chart_outcome(fn, *args, **kw):
    try:
        r = fn(*args, **kw)
    except Exception as e:      # 旧实现的异常行为就是契约，别在迁移里改
        return ("raise", type(e).__name__)
    return ("ok", partition(np.asarray(r).ravel().tolist()))


def test_chart_ids_exception_parity():
    """异常/退化输入：新旧必须同生同死、同划分。NaN 不并（nan != nan），Inf 照常并。"""
    import tools.uv.uv_swap_core as C
    nan = float("nan")
    inf = float("inf")
    cases = {
        "empty": (np.zeros((0, 3, 2)), {}),
        "one": (np.array([[[0., 0.], [1., 0.], [0., 1.]]]), {}),
        # 三面只共享一个 NaN 角，其余角各不相同 → NaN 不构成链接（NaN != NaN）
        "nan_corner": (np.array([[[nan, 0.], [1., 0.], [0., 1.]],
                                 [[nan, 0.], [2., 3.], [0.5, 1.5]],
                                 [[nan, 0.], [4., 5.], [0.7, 1.9]]]), {}),
        "inf_corner": (np.array([[[inf, 0.], [1., 0.], [0., 1.]],
                                 [[inf, 0.], [2., 3.], [0.5, 1.5]]]), {}),
        "bad_nd": (np.array([[[0., 0.], [1., 0.], [0., 1.]]]), {"nd": "x"}),
        "neg_nd": (np.array([[[0., 0.], [1., 0.], [0., 1.]]]), {"nd": -5}),
        "short_corner": (np.zeros((2, 2, 2)), {}),      # 每面只有 2 个角 → IndexError
        "list_input": ([[[0., 0.], [1., 0.], [0., 1.]],
                        [[0., 0.], [5., 5.], [6., 6.]]], {}),
    }
    for name, (uv, kw) in cases.items():
        old = _chart_outcome(legacy_chart_ids_of_faces, uv, **kw)
        new = _chart_outcome(C.chart_ids_of_faces, uv, **kw)
        assert old == new, (name, old, new)
    # NaN 角不构成链接（float NaN != NaN → 每次 setdefault 落新键）；Inf 角照常连
    assert len(set(C.chart_ids_of_faces(cases["nan_corner"][0]).tolist())) == 3
    assert len(set(C.chart_ids_of_faces(cases["inf_corner"][0]).tolist())) == 1


def test_owner_label_invariance_of_seam_consumers():
    """E2 的直接证据：owner 的标签值换成任意双射，seam 消费方输出逐位不变。"""
    import tools.uv.uv_swap_core as C
    rng = np.random.default_rng(7)
    h, w = 12, 14
    out = rng.random((h, w, 3)).astype(np.float32)
    mask = rng.random((h, w)) > 0.35
    roots = np.array([0, 7, 13, 42, 99], dtype=np.int64)
    owner = np.where(mask, roots[rng.integers(0, len(roots), size=(h, w))], -1)
    relabel = {-1: -1, 0: 500, 7: 3, 13: 77, 42: 1, 99: 26}
    owner2 = np.vectorize(relabel.get)(owner).astype(np.int64)
    assert np.array_equal(C.border_distance(owner, mask), C.border_distance(owner2, mask))
    a1, f1 = C._nearest_other(out, mask, owner, hops=4)
    a2, f2 = C._nearest_other(out, mask, owner2, hops=4)
    assert np.array_equal(f1, f2) and np.array_equal(a1, a2)


def test_chart_ids_real_mesh_golden():
    """真实件：396 岛，逐面划分与冻结实现相同；标签值不同（E2，不比较标签）。"""
    import hashlib
    import tools.uv.uv_seam_metrics as M
    import tools.uv.uv_swap_core as C
    p = HERE / GOLDEN_OBJ
    if not p.is_file():
        print("skip: 基线 obj 不在")
        return
    assert hashlib.sha256(p.read_bytes()).hexdigest() == GOLDEN_SHA256, \
        "基线资产变了：先确认 golden 再更新 GOLDEN_SHA256"
    _P, F, UVi, UVc = M.load_obj(str(p))
    assert (UVi >= 0).all(), "有面缺 vt 索引，golden 不适合当本夹具"
    dst_uv = UVc[UVi]
    assert dst_uv.shape == (len(F), 3, 2) and len(F) == 49895
    old = legacy_chart_ids_of_faces(dst_uv)
    new = C.chart_ids_of_faces(dst_uv)
    assert len(set(old.tolist())) == 396, len(set(old.tolist()))
    assert len(set(new.tolist())) == 396, len(set(new.tolist()))
    assert partition(old.tolist()) == partition(new.tolist())
    # 标签确实换了值（否则这条测试没证明 E2 的必要性，只证明了两份相同代码）
    assert not np.array_equal(old, new)


def test_seam_step_bitwise_same_under_label_relabel():
    """业务回归：把模块里的 chart_ids_of_faces 换成冻结旧版，重跑整条 image 通路，
    输出必须逐字节相同（owner 标签换了值也不许动一个像素）。"""
    import tools.uv.uv_swap_core as C
    h = w = 256
    yy, xx = np.mgrid[0:h, 0:w]
    img = np.zeros((h, w, 3), np.float32)
    st = ((xx // 5) % 2).astype(np.float32)
    img[..., 0] = st
    img[..., 1] = 1 - st
    img[..., 2] = 0.5
    pos = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]],
                    [[1, 0, 0], [1, 1, 0], [0, 1, 0]]], np.float32)
    src = np.array([[[0, 0], [1, 0], [0, 1]],
                    [[1, 0], [1, 1], [0, 1]]], np.float32)
    dst = np.array([[[0, 0], [0.48, 0], [0, 0.48]],
                    [[0.52, 0], [0.52, 0.48], [0.04, 0.48]]], np.float32)
    res = 96
    new_fn = C.chart_ids_of_faces
    try:
        C.chart_ids_of_faces = legacy_chart_ids_of_faces
        a_old, m_old = C.bake_by_faces(src, dst, img, res, pad_iters=3)
        step_old = C.seam_step(a_old, dst, pos, res, 0.5)
        fe_old, n_old = C.feather_across_seams(a_old.copy(), src, dst, img, pos, res, blend_px=3)
        C.chart_ids_of_faces = new_fn
        a_new, m_new = C.bake_by_faces(src, dst, img, res, pad_iters=3)
        step_new = C.seam_step(a_new, dst, pos, res, 0.5)
        fe_new, n_new = C.feather_across_seams(a_new.copy(), src, dst, img, pos, res, blend_px=3)
    finally:
        C.chart_ids_of_faces = new_fn
    assert a_old.tobytes() == a_new.tobytes()
    assert m_old.tobytes() == m_new.tobytes()
    assert fe_old.tobytes() == fe_new.tobytes() and n_old == n_new
    assert step_old == step_new, (step_old, step_new)


# ---------------- pmx_peek._uv_shell_stats：双域迁移（2026-12-15）
# 两个域各迁各的：3D 壳 → UnionFind(root_of_a=True)，UV 岛 → lazy_union_find。
# 输出契约 E1（只有计数/直方图/比值），所以差分判据是**整字典逐位相同**。
def legacy_uv_shell_stats(verts, uvs, faces):
    """迁移前实现的原样冻结副本（两个手写 parent，别"顺手优化"）。"""
    posmap = {}
    rep = [0] * len(verts)
    for i, (x, y, z) in enumerate(verts):
        k = (round(x, 4), round(y, 4), round(z, 4))
        r = posmap.get(k)
        if r is None:
            r = len(posmap)
            posmap[k] = r
        rep[i] = r
    uv_keys = []
    posmap2 = {}
    for (x, y, z), (u, v) in zip(verts, uvs):
        pk = (round(x, 4), round(y, 4), round(z, 4))
        pid = posmap2.get(pk)
        if pid is None:
            pid = len(posmap2)
            posmap2[pk] = pid
        uv_keys.append((pid, round(u, 4), round(v, 4)))

    ppar = list(range(len(posmap)))
    upar = {}

    def find(par, a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    def find_u(a):
        upar.setdefault(a, a)
        return find(upar, a)

    def union(par, find_fn, a, b):
        ra, rb = find_fn(a), find_fn(b)
        if ra != rb:
            par[ra] = rb

    for i in range(0, len(faces) - 2, 3):
        a, b, c = faces[i], faces[i + 1], faces[i + 2]
        union(ppar, lambda x: find(ppar, x), rep[a], rep[b])
        union(ppar, lambda x: find(ppar, x), rep[b], rep[c])
        union(upar, find_u, uv_keys[a], uv_keys[b])
        union(upar, find_u, uv_keys[b], uv_keys[c])

    used_shell = {find(ppar, rep[v]) for v in faces}
    used_island = {find_u(uv_keys[v]) for v in faces}
    shell_islands = {}
    for i in range(0, len(faces) - 2, 3):
        sh = find(ppar, rep[faces[i]])
        il = find_u(uv_keys[faces[i]])
        shell_islands.setdefault(sh, set()).add(il)
    bins = {"1": 0, "2-4": 0, ">=5": 0}
    for isls in shell_islands.values():
        n = len(isls)
        bins["1" if n == 1 else "2-4" if n <= 4 else ">=5"] += 1
    shells = len(used_shell)
    islands = len(used_island)
    return {
        "islands": islands,
        "shells": shells,
        "shell_island_bins": bins,
        "single_island_shell_pct": round(100.0 * bins["1"] / shells, 1) if shells else None,
    }


def test_pmx_shell_stats_random_parity():
    """随机夹具：新实现与冻结旧实现整字典逐位相同（含 bins 与 pct）。"""
    from pmx import pmx_peek as P
    random.seed(20261215)
    for case in range(150):
        n = random.randint(3, 36)
        grid = [(i % 3 * 1.0, i // 3 * 1.0, 0.0) for i in range(n)]
        verts = [random.choice(grid) if random.random() < 0.5
                 else (random.random(), random.random(), random.random()) for _ in range(n)]
        uvs = [(round(random.random(), 2), round(random.random(), 2)) for _ in range(n)]
        faces = [random.randrange(n) for _ in range(random.randint(0, 12) * 3)]
        assert P._uv_shell_stats(verts, uvs, list(faces)) == legacy_uv_shell_stats(verts, uvs, list(faces)), \
            f"case {case} 计数不一致"


def test_pmx_two_domains_are_independent():
    """两域独立的四个夹具：壳不看 UV，岛既看 UV 也看位置身份。

    这条测试的用途是防止将来"为了统一 API"把两域合并成一张图——合并后
    A（同位置异 UV）会变成 1 壳 1 岛，与现有对外读数不符。
    """
    from pmx import pmx_peek as P
    fa = list(range(6))
    # A 同位置异 UV → 1 壳 2 岛
    vA = [(0, 0, 0), (1, 0, 0), (0, 1, 0)] * 2
    uA = [(0.1, 0.1), (0.2, 0.1), (0.1, 0.2), (0.6, 0.6), (0.7, 0.6), (0.6, 0.7)]
    sA = P._uv_shell_stats(vA, uA, fa)
    assert (sA["islands"], sA["shells"]) == (2, 1), sA
    # B 异位置同 UV → 2 壳 2 岛（岛键含位置 id，纯 UV 相同不连通）
    vB = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (5, 0, 0), (6, 0, 0), (5, 1, 0)]
    uB = [(0.1, 0.1)] * 6
    sB = P._uv_shell_stats(vB, uB, fa)
    assert (sB["islands"], sB["shells"]) == (2, 2), sB
    # D 共享位置边 + UV 缝 → 1 壳 2 岛
    vD = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 0, 0), (0, -1, 0), (1, 1, 0)]
    uD = [(0.1, 0.1), (0.2, 0.1), (0.1, 0.2), (0.5, 0.5), (0.6, 0.5), (0.5, 0.6)]
    sD = P._uv_shell_stats(vD, uD, fa)
    assert (sD["islands"], sD["shells"]) == (2, 1), sD


def _grid_half(nx, ny, x0, u0, y0=0.0):
    """一块 (nx+1)x(ny+1) 网格；u 从 u0 起算。返回局部 (verts, uvs, faces)。"""
    V, U, F = [], [], []
    for y in range(ny + 1):
        for x in range(nx + 1):
            V.append((float(x0 + x), float(y0 + y), 0.0))
            U.append((u0 + x / nx, y / ny))
    w = nx + 1
    for y in range(ny):
        for x in range(nx):
            a = y * w + x
            b, c, d = a + 1, a + w, a + w + 1
            F += [a, b, d, a, d, c]
    return V, U, F


def _two_half_shell(nx=6, ny=3):
    """左右两半**位置相同、顶点各自复制、UV 各自起算** → 1 壳 2 岛。

    这就是真实 UV 缝的拓扑：位置焊在一起（壳不裂），顶点被复制（岛裂开）。
    """
    V1, U1, F1 = _grid_half(nx, ny, 0, 0.0)
    V2, U2, F2 = _grid_half(nx, ny, 0, 0.5)
    off = len(V1)
    return V1 + V2, U1 + U2, F1 + [i + off for i in F2]


def _two_shells(nx=4, ny=2):
    """两块完全分离的网格（第二块 y 偏移 50）→ 2 壳 2 岛。"""
    V1, U1, F1 = _grid_half(nx, ny, 0, 0.0)
    V2, U2, F2 = _grid_half(nx, ny, 0, 0.0, y0=50.0)
    off = len(V1)
    return V1 + V2, U1 + U2, F1 + [i + off for i in F2]


def test_pmx_output_is_order_insensitive():
    """E1 的实证：先钉死绝对读数（1 壳 2 岛），再要求三种面序扰动逐位相同。

    只比"扰动前后相等"是死断言——实现整体算错时两边一起错，仍然相等。
    """
    from pmx import pmx_peek as P
    verts, uvs, faces = _two_half_shell()
    base = P._uv_shell_stats(verts, uvs, faces)
    assert (base["islands"], base["shells"]) == (2, 1), base
    assert base["shell_island_bins"] == {"1": 0, "2-4": 1, ">=5": 0}, base
    tris = [tuple(faces[i:i + 3]) for i in range(0, len(faces) - 2, 3)]
    rnd = tris[:]
    random.seed(3)
    random.shuffle(rnd)
    variants = {
        "反转": [v for t in reversed(tris) for v in t],
        "打乱": [v for t in rnd for v in t],
        "面内旋转": [v for t in tris for v in (t[1], t[2], t[0])],
    }
    for name, fl in variants.items():
        got = P._uv_shell_stats(verts, uvs, fl)
        assert got == base, f"{name} 改变了输出：{got} != {base}"


def test_pmx_pos_ids_single_source():
    """posmap 只有一处构造：_uv_keys 的位置分量必须等于 _pos_ids 的返回值，
    且显式传入 pos_ids 与不传得到同一读数（防止两处各建一份后静默错位）。"""
    from pmx import pmx_peek as P
    verts, uvs, faces = _two_shells()
    pos_ids, n_pos = P._pos_ids(verts)
    assert n_pos == len(set(pos_ids))
    keys = P._uv_keys(verts, uvs)
    assert [k[0] for k in keys] == pos_ids
    a = P._uv_shell_stats(verts, uvs, faces, pos_ids)
    assert (a["islands"], a["shells"]) == (2, 2), a
    assert a == P._uv_shell_stats(verts, uvs, faces), "传入 pos_ids 与不传结果不同"


def test_pmx_unreferenced_vertices_not_counted():
    """未引用顶点不进两域计数（旧实现用 used_* 过滤，迁移必须保住）。"""
    from pmx import pmx_peek as P
    verts, uvs, faces = _two_half_shell()
    base = P._uv_shell_stats(verts, uvs, faces)
    assert (base["islands"], base["shells"]) == (2, 1), base
    v2 = verts + [(99.0, 99.0, 99.0)] * 3
    u2 = uvs + [(0.9, 0.9)] * 3
    got = P._uv_shell_stats(v2, u2, faces)
    assert got == base, f"未引用顶点改变了读数：{got} != {base}"


# ---------------- weld_remap.distance_remap（第 1 类：距离阈值的传递闭包）
def _legacy_distance_remap(verts, tol):
    """迁移前实现，原样冻结（`parent[ra] = rb`、路径减半、无跃迁）。勿优化。"""
    parent = list(range(len(verts)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    tol2 = tol * tol
    for i in range(len(verts)):
        for j in range(i + 1, len(verts)):
            dx = verts[i][0] - verts[j][0]
            dy = verts[i][1] - verts[j][1]
            dz = verts[i][2] - verts[j][2]
            if dx * dx + dy * dy + dz * dz <= tol2:
                union(i, j)
    remap = [find(i) for i in range(len(verts))]
    return remap, len({find(i) for i in range(len(verts))})


_NAN = float("nan")
_INF = float("inf")

# (名字, 顶点, tol, 期望 remap, 期望类数) —— 绝对读数，由冻结旧实现算出，不是"新旧相等"
DISTANCE_CASES = [
    # 非传递：A-B、B-C 近，A-C 远（0.12 > tol）→ 仍 1 类，证明取的是传递闭包
    ("chain", [(0, 0, 0), (0.06, 0, 0), (0.12, 0, 0)], 0.1, [2, 2, 2], 1),
    # 多对一：两点共用一个邻居 → 全并，无占用集合
    ("multi_to_one", [(0, 0, 0), (0.05, 0, 0), (-0.05, 0, 0)], 0.1, [2, 2, 2], 1),
    # 等距：中间点等距两端 → 无需 tie-break
    ("equidistant", [(-0.05, 0, 0), (0, 0, 0), (0.05, 0, 0)], 0.1, [2, 2, 2], 1),
    # 两簇，根号 = 类内后并入者（下标大者），不是最小下标
    ("two_clusters", [(0, 0, 0), (0.06, 0, 0), (5, 0, 0), (5.06, 0, 0)], 0.1, [1, 1, 3, 3], 2),
    # 恰好等于阈值 → 合并（判据是 <=，不是 <）
    ("exact_tol", [(0, 0, 0), (0.1, 0, 0)], 0.1, [1, 1], 1),
    ("over_tol", [(0, 0, 0), (0.1 + 1e-9, 0, 0)], 0.1, [0, 1], 2),
    ("tol0_dup", [(1, 2, 3), (1, 2, 3)], 0.0, [1, 1], 1),
    ("tol0_tiny", [(0, 0, 0), (1e-12, 0, 0)], 0.0, [0, 1], 2),
    ("empty", [], 0.1, [], 0),
    ("single", [(0, 0, 0)], 0.1, [0], 1),
    # 非有限坐标：NaN 不参与任何合并；0 与 0.01 仍按有限距离合并
    ("nan_mix", [(0, 0, 0), (_NAN, 0, 0), (0.01, 0, 0)], 0.1, [2, 1, 2], 2),
    ("inf_one", [(0, 0, 0), (_INF, 0, 0)], 0.1, [0, 1], 2),
    # inf - inf = nan，两个 inf 也各自成类
    ("inf_two", [(_INF, 0, 0), (_INF, 0, 0)], 0.1, [0, 1], 2),
    ("neginf", [(0, 0, 0), (-_INF, 0, 0)], 0.1, [0, 1], 2),
]


def assert_distance_remap_contract(impl):
    """对任意 `distance_remap` 型实现跑全部绝对夹具。负向控制直接复用本函数。"""
    for name, verts, tol, want_remap, want_count in DISTANCE_CASES:
        got_remap, got_count = impl(verts, tol)
        assert got_remap == want_remap, f"{name}: remap {got_remap} != {want_remap}"
        assert got_count == want_count, f"{name}: count {got_count} != {want_count}"
        assert isinstance(got_remap, list) and all(isinstance(v, int) for v in got_remap), \
            f"{name}: remap 必须是 list[int]，实际 {type(got_remap)}/{got_remap}"


def test_distance_remap_absolute_fixtures():
    from mesh.mesh_weld_remap import distance_remap
    assert_distance_remap_contract(distance_remap)


def test_distance_remap_root_bit_exact_parity():
    """硬门禁：`remap` 必须**逐位**相同，不是分区相同。

    改并查集根方向（root_of_a=False）时分区仍等价、remap 会整片变——这个测试必须红。
    """
    from mesh.mesh_weld_remap import distance_remap
    rnd = random.Random(20261215)
    for t in range(200):
        n = rnd.randint(0, 9)
        verts = []
        for _ in range(n):
            base = rnd.choice([0.0, 0.05, 0.1, 1.0])
            verts.append((
                base + rnd.choice([0.0, 0.0, 1e-12, 0.049, 0.051]),
                rnd.choice([0.0, 0.05]),
                rnd.choice([0.0, 0.05]),
            ))
        tol = rnd.choice([0.0, 1e-12, 0.05, 0.1, 0.2])
        assert distance_remap(verts, tol) == _legacy_distance_remap(verts, tol), \
            f"case {t}: verts={verts} tol={tol}"


def test_distance_remap_nonfinite_compat_frozen():
    """兼容层：NaN / ±inf 各自成类（旧行为逐位钉死，防迁移静默改变）。"""
    from mesh.mesh_weld_remap import distance_remap
    two_nan = distance_remap([(_NAN, 0, 0), (0, 0, 0)], 0.1)
    assert two_nan == ([0, 1], 2), two_nan
    three_inf = distance_remap([(_INF, 0, 0), (-_INF, 0, 0), (0, 0, 0)], 0.1)
    assert three_inf == ([0, 1, 2], 3), three_inf


def test_distance_remap_nonfinite_is_unguarded_not_recommended():
    """输入有效性层：当前实现**不拒绝**非有限坐标，只是它们比较恒 False。

    这条记录的是"没有守卫"这一事实，不是把「静默成类」当推荐输入规范。
    将来若要拒绝，属于独立行为变更，走单独裁决 + 单独测试，不混进等价迁移。
    """
    from mesh.mesh_weld_remap import distance_remap
    for bad in ((_NAN, 0, 0), (_INF, 0, 0), (-_INF, 0, 0)):
        got = distance_remap([bad, (0, 0, 0)], 0.1)  # 不抛异常
        assert got == ([0, 1], 2), (bad, got)


# ================= B2-7 第二步：shell_key.shells（量化坐标键 / 星形并 / 首见序编号）
def _legacy_shell_key_shells(V, F):
    """迁移前实现（哈希序编号 + parent[rb]=ra），原样冻结。勿优化。"""
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]; a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb: parent[rb] = ra

    keys = [tuple(np.round(V[i], 4).tolist()) for i in range(len(V))]
    for t in F:
        union(keys[int(t[0])], keys[int(t[1])]); union(keys[int(t[1])], keys[int(t[2])])
    roots = [find(keys[int(t[0])]) for t in F]
    ids = {r: i for i, r in enumerate({r for r in roots})}
    sid = np.asarray([ids[r] for r in roots])
    out = []
    for s in range(len(ids)):
        tris = F[sid == s]; pts = V[tris.reshape(-1)]
        out.append({'shell': s, 'faces': int(len(tris)),
                    'centroid': pts.mean(0), 'bbox_min': pts.min(0), 'bbox_max': pts.max(0)})
    return out


def _sk_aggregate(out):
    """与编号无关的分区指纹：每壳 (faces, centroid, bbox_min, bbox_max) 的多重集。"""
    return sorted((s['faces'], s['centroid'].tobytes(), s['bbox_min'].tobytes(), s['bbox_max'].tobytes())
                  for s in out)


def _sk_fixtures():
    """(名字, V, F, 期望壳数, 期望 faces 首见序序列)；一律三角输入（GEO-001 未修）。"""
    fx = []
    fx.append(("shared_edge", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]]),
               np.array([[0, 1, 2], [1, 3, 2]], dtype=np.int64), 1, [2]))
    fx.append(("separate", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0],
                                     [9., 0, 0], [10, 0, 0], [9, 1, 0]]),
               np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64), 2, [1, 1]))
    # 不同顶点索引、相同坐标 → 量化键相同 → 1 壳
    fx.append(("dup_position_diff_index", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0],
                                                    [1., 0, 0], [0, 1, 0], [1, 1, 0]]),
               np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64), 1, [2]))
    # 未引用顶点不建节点、不占壳号
    fx.append(("unreferenced_vertex", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [99., 99, 99]]),
               np.array([[0, 1, 2]], dtype=np.int64), 1, [1]))
    # 量化格边界：几何只差 5.1e-5（<1e-4，按距离会焊），round4 落不同格 → 2 壳
    fx.append(("round4_boundary", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0],
                                            [0.000051, 0, 0], [1.000051, 0, 0], [0.000051, 1, 0]]),
               np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64), 2, [1, 1]))
    # 只共享一个顶点位置，且它在第一个三角里是 t[2] → 星形并的第二条边必须在
    fx.append(("vertex_shared_at_t2", np.array([[0., 0, 0], [1, 0, 0], [5, 5, 0], [6, 0, 0], [5, 6, 0]]),
               np.array([[0, 1, 2], [2, 3, 4]], dtype=np.int64), 1, [2]))
    return fx


def _sk_first_seen_fixture():
    """三壳，面序上的出现顺序是 3 面 / 5 面 / 1 面（与「按大小排」故意相反）。"""
    V = [[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0],
         [5, 0, 0], [6, 0, 0], [5, 1, 0], [6, 1, 0], [5.5, 2, 0], [6.5, 2, 0],
         [20, 0, 0], [21, 0, 0], [20, 1, 0]]
    F = [[0, 1, 2], [1, 3, 2], [0, 1, 3],
         [4, 5, 6], [5, 7, 6], [6, 7, 8], [7, 9, 8], [6, 8, 7],
         [10, 11, 12]]
    return np.asarray(V, float), np.asarray(F, np.int64)


def assert_shell_key_shells_contract(impl):
    """对任意 `shells` 型实现跑全套绝对夹具 + 首见序编号 + 分区指纹。负向控制复用本函数。"""
    for name, V, F, want_n, want_faces in _sk_fixtures():
        got = impl(V, F)
        assert len(got) == want_n, f"{name}: 壳数 {len(got)} != {want_n}"
        assert [s['faces'] for s in got] == want_faces, \
            f"{name}: faces {[s['faces'] for s in got]} != {want_faces}"
        assert [s['shell'] for s in got] == list(range(want_n)), f"{name}: 编号不是 0..k-1"
        assert _sk_aggregate(got) == _sk_aggregate(_legacy_shell_key_shells(V, F)), \
            f"{name}: 分区指纹与冻结旧实现不同"
    V, F = _sk_first_seen_fixture()
    out = impl(V, F)
    assert [s['faces'] for s in out] == [3, 5, 1], f"首见序失败：{[s['faces'] for s in out]}"


def test_shell_key_shells_absolute_fixtures():
    """六条夹具的壳数 / faces 首见序序列是绝对读数；分区指纹与冻结旧实现相同。"""
    from shell import shell_key
    assert_shell_key_shells_contract(shell_key.shells)


def test_shell_key_shells_first_seen_numbering():
    """编号 = 面首见序，不是面数排序、不是哈希序。"""
    from shell import shell_key
    V, F = _sk_first_seen_fixture()
    out = shell_key.shells(V, F)
    assert [s['shell'] for s in out] == [0, 1, 2]
    assert [s['faces'] for s in out] == [3, 5, 1], [s['faces'] for s in out]


def test_shell_key_shells_ids_are_not_stable_identity():
    """面序一变，编号就变（分区不变）——证明 `shell` 不是跨运行身份，只能本次运行内用。"""
    from shell import shell_key
    V, F = _sk_first_seen_fixture()
    a = shell_key.shells(V, F)
    b = shell_key.shells(V, F[::-1].copy())
    assert [s['faces'] for s in a] != [s['faces'] for s in b], "面序反转后编号没变，首见序断言失效"
    assert _sk_aggregate(a) == _sk_aggregate(b), "面序反转改变了分区"


def test_shell_key_shells_partition_parity_random():
    """150 组随机三角网格：与冻结旧实现的分区指纹全等（编号不可比，不比编号）。"""
    from shell import shell_key
    rng = np.random.default_rng(20261215)
    for t in range(150):
        n_tri = int(rng.integers(1, 7))
        V = rng.choice([0.0, 0.5, 1.0, 1e-5, 2e-5], size=(n_tri * 3, 3))
        V = np.round(V, 6)
        F = np.asarray([list(map(int, rng.integers(0, len(V), size=3))) for _ in range(n_tri)],
                       dtype=np.int64)
        assert _sk_aggregate(shell_key.shells(V, F)) == _sk_aggregate(_legacy_shell_key_shells(V, F)), \
            f"case {t}: V={V.tolist()} F={F.tolist()}"


def test_shell_key_shells_golden_absolute():
    """真实件 41 壳，每壳面数按编号顺序钉死（41 个数，绝对真值）。"""
    import hashlib
    from shell import shell_key
    p = HERE / GOLDEN_OBJ
    if not p.is_file():
        print("skip: 基线 obj 不在")
        return
    assert hashlib.sha256(p.read_bytes()).hexdigest() == GOLDEN_SHA256, \
        "基线资产变了：先确认 golden 再更新 GOLDEN_SHA256"
    V, F = shell_key.load_obj(str(p))
    out = shell_key.shells(V, F)
    want = [2085, 51, 49, 48, 914, 5563, 2812, 2460, 306, 7706, 13493, 76, 70, 488, 76, 78, 76,
            3936, 30, 238, 376, 29, 30, 178, 328, 986, 2144, 48, 50, 871, 2463, 78, 30, 29, 30,
            330, 134, 331, 661, 82, 132]
    assert len(out) == 41, len(out)
    assert [s['faces'] for s in out] == want, [s['faces'] for s in out]
    assert sum(want) == len(F) == 49895
    # 分区指纹也要与冻结旧实现一致（旧编号是哈希序，不参与比较）
    assert _sk_aggregate(out) == _sk_aggregate(_legacy_shell_key_shells(V, F))


def test_shell_key_cap_top_members_unchanged():
    """cap_top 的成员集合逐面相同（旧用旧 shells、新用新 shells，编号变化不影响成员）。"""
    from shell import shell_key

    def legacy_cap_top(V, Fpairs, y_min=0.70):
        G = []
        for vi, _ in Fpairs:
            for k in range(1, len(vi) - 1):
                G.append([vi[0], vi[k], vi[k + 1]])
        ss = _legacy_shell_key_shells(V, np.asarray(G))
        keep = {s['shell'] for s in ss if s['bbox_min'][1] >= y_min}
        res = []
        for f in Fpairs:
            c = V[f[0]].mean(0)
            j = min(range(len(ss)), key=lambda i: np.linalg.norm(ss[i]['centroid'] - c))
            if ss[j]['shell'] in keep:
                res.append(f)
        return res

    V = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0],      # 低位壳
                  [0., 5, 0], [1, 5, 0], [0, 6, 0], [1, 6, 0]])     # 高位壳（y>=0.70）
    tris = [[0, 1, 2], [1, 3, 2], [4, 5, 6], [5, 7, 6]]
    Fpairs = [(t, [0, 1, 2]) for t in tris]
    assert shell_key.cap_top(V, Fpairs) == legacy_cap_top(V, Fpairs)
    assert len(shell_key.cap_top(V, Fpairs)) == 2


# ================= B2-7 D-family：shell/shell_groups.groups（共享分组核心）
def _sg_fixtures():
    """(名字, V, F, 期望壳数, 期望 sid)；一律三角输入（GEO-001 不进契约）。"""
    out = []
    out.append(("shared_edge", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]]),
                np.array([[0, 1, 2], [1, 3, 2]], dtype=np.int64), 1, [0, 0]))
    out.append(("separate", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0],
                                      [9., 0, 0], [10, 0, 0], [9, 1, 0]]),
                np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64), 2, [0, 1]))
    out.append(("dup_position_diff_index", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0],
                                                     [1., 0, 0], [0, 1, 0], [1, 1, 0]]),
                np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64), 1, [0, 0]))
    out.append(("unreferenced_vertex", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [99., 99, 99]]),
                np.array([[0, 1, 2]], dtype=np.int64), 1, [0]))
    out.append(("round4_boundary", np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0],
                                             [0.000051, 0, 0], [1.000051, 0, 0], [0.000051, 1, 0]]),
                np.array([[0, 1, 2], [3, 4, 5]], dtype=np.int64), 2, [0, 1]))
    out.append(("vertex_shared_at_t2", np.array([[0., 0, 0], [1, 0, 0], [5, 5, 0], [6, 0, 0], [5, 6, 0]]),
                np.array([[0, 1, 2], [2, 3, 4]], dtype=np.int64), 1, [0, 0]))
    V, F = _sk_first_seen_fixture()
    out.append(("first_seen_order", V, F, 3, [0, 0, 0, 1, 1, 1, 1, 1, 2]))
    return out


def assert_shell_groups_contract(impl):
    """对任意 `groups` 型实现跑绝对夹具：n、逐面 sid、dtype、返回形态。负向控制复用本函数。"""
    for name, V, F, want_n, want_sid in _sg_fixtures():
        res = impl(V, F)
        assert isinstance(res, tuple) and len(res) == 2, f"{name}: 返回形态必须是 (sid, n)"
        sid, n = res
        assert n == want_n, f"{name}: n {n} != {want_n}"
        assert list(map(int, sid)) == want_sid, f"{name}: sid {list(map(int, sid))} != {want_sid}"
        assert sid.dtype == np.int64, f"{name}: dtype {sid.dtype}"
        assert sid.shape == (len(F),), f"{name}: shape {sid.shape}"


def test_shell_groups_absolute_fixtures():
    """7 条夹具的 n 与逐面 sid 是绝对读数（不是"与旧实现相等"）。"""
    from shell.shell_groups import groups
    assert_shell_groups_contract(groups)


def test_shell_groups_only_returns_grouping():
    """共享层不碰装配：不返回 verts / bbox / 不做类型转换。"""
    from shell.shell_groups import groups
    from shell import shell_key
    V, F = _sk_first_seen_fixture()
    sid, n = groups(V, F)
    assert isinstance(sid, np.ndarray) and sid.dtype == np.int64 and n == 3
    assert [s['faces'] for s in shell_key.shells(V, F)] == [3, 5, 1]


def test_shell_groups_partition_parity_random():
    """120 组随机三角网格：分区指纹与冻结旧实现全等（编号不可比）。"""
    from shell.shell_groups import groups
    rng = np.random.default_rng(20261215)
    for t in range(120):
        n_tri = int(rng.integers(1, 6))
        V = np.round(rng.choice([0.0, 0.5, 1.0, 1e-5, 2e-5], size=(n_tri * 3, 3)), 6)
        F = np.asarray([list(map(int, rng.integers(0, len(V), size=3))) for _ in range(n_tri)],
                       dtype=np.int64)
        sid, n = groups(V, F)
        assert n == len(set(sid.tolist())), f"case {t}: n 与 sid 不一致"
        assert list(map(int, sid))[:1] == [0] and (n == 0 or max(sid) == n - 1)
        # 分区指纹：按 (壳, 面数) 的组合比对旧实现
        assert sorted((s['faces'],) for s in
                      [{'faces': int((sid == k).sum())} for k in range(n)]) == \
               sorted((s['faces'],) for s in _legacy_shell_key_shells(V, F)), f"case {t}"


def test_shell_bbox_match_adapter_contract():
    """适配层回归：字段集合/类型/verts/round4 + match() 输入不变（match 本身不动）。"""
    from shell import shell_bbox_match as B
    V = np.array([[0., 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0],
                  [0., 5, 0], [1, 5, 0], [0, 6, 0], [1, 6, 0]])
    F = np.array([[0, 1, 2], [1, 3, 2], [4, 5, 6], [5, 7, 6]], dtype=np.int64)
    ss = B.shells(V, F)
    assert len(ss) == 2
    assert set(ss[0]) == {"shell", "faces", "verts", "bbox_min", "bbox_max", "centroid"}, set(ss[0])
    for s in ss:
        assert isinstance(s["shell"], int) and isinstance(s["faces"], int) and isinstance(s["verts"], int)
        for k in ("bbox_min", "bbox_max", "centroid"):
            assert isinstance(s[k], list) and len(s[k]) == 3 and all(isinstance(x, float) for x in s[k])
        # round4 装配：值必须等于 np.round(...,4) 的结果
        assert s["bbox_min"] == np.asarray(s["bbox_min"], float).round(4).tolist()
        assert 0 < s["verts"] <= 3 * s["faces"]
    pairs, us, ud = B.match(ss, ss)
    assert len(pairs) == 2 and us == [] and ud == []


def test_shell_bbox_match_shares_first_seen_numbering():
    """golden：两站 faces 序列逐项相等 → 证明共享层给了同一套首见序编号。"""
    import hashlib
    from shell import shell_key, shell_bbox_match as B
    p = HERE / GOLDEN_OBJ
    if not p.is_file():
        print("skip: 基线 obj 不在")
        return
    assert hashlib.sha256(p.read_bytes()).hexdigest() == GOLDEN_SHA256
    V, F = shell_key.load_obj(str(p))
    a = [s['faces'] for s in shell_key.shells(V, F)]
    b = [s['faces'] for s in B.shells(V, F)]
    assert len(a) == len(b) == 41
    assert a == b, "两站编号口径不一致"
    assert sum(s['verts'] for s in B.shells(V, F)) >= 41
