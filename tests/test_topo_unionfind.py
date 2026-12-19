"""并查集：UnionFind 与仓内手写版必须逐位同根（含 quad_seam 的「重赋 parent」场景）。"""
import itertools
import random
import unittest

from core.topo import UnionFind, lazy_union_find


def _legacy(n, edges):
    parent = list(range(n))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for a, b in edges:
        union(a, b)
    return [find(i) for i in range(n)]


def _new(n, edges):
    uf = UnionFind(n)
    for a, b in edges:
        uf.union(a, b)
    return [uf.find(i) for i in range(n)]


class UnionFindTest(unittest.TestCase):
    def test_single_point(self):
        self.assertEqual(_new(1, []), [0])

    def test_two_shells(self):
        e = [(0, 1), (1, 2), (3, 4), (4, 5)]
        self.assertEqual(_new(6, e), _legacy(6, e))
        r = _new(6, e)
        self.assertNotEqual(r[0], r[3])

    def test_three_shells_plus_self_loop(self):
        e = [(0, 1), (2, 2), (3, 4), (5, 6), (6, 3)]
        self.assertEqual(_new(7, e), _legacy(7, e))
        self.assertEqual(len(set(_new(7, e))), 3)

    def test_chain_1000(self):
        e = [(i, i + 1) for i in range(999)]
        self.assertEqual(_new(1000, e), _legacy(1000, e))
        self.assertEqual(len(set(_new(1000, e))), 1)

    def test_random_graphs(self):
        rnd = random.Random(20261211)
        for _ in range(200):
            n = rnd.randint(1, 60)
            e = [(rnd.randrange(n), rnd.randrange(n)) for _ in range(rnd.randint(0, n * 2))]
            self.assertEqual(_new(n, e), _legacy(n, e), f"n={n} edges={e[:6]}")

    def test_two_scopes_are_independent(self):
        """旧版两段重赋 parent 会互相污染；实例化后互不可见。"""
        a = UnionFind(4)
        b = UnionFind(4)
        a.union(0, 1)
        b.union(2, 3)
        self.assertEqual(a.find(0), a.find(1))
        self.assertNotEqual(a.find(0), a.find(2))
        self.assertNotEqual(b.find(0), b.find(2))

    def test_root_of_a_matches_legacy_factories(self):
        """ra→rb 挂向（lazy/list/topology 三个工厂的口径）必须与 rb→ra 只差根编号、连通块相同。"""
        n, e = 6, [(0, 1), (3, 4)]
        a = UnionFind(n)
        b = UnionFind(n, root_of_a=True)
        for x, y in e:
            a.union(x, y)
            b.union(x, y)
        ga = {frozenset(v) for v in a.groups().values()}
        gb = {frozenset(v) for v in b.groups().values()}
        self.assertEqual(ga, gb)
        self.assertEqual([b.find(i) for i in range(n)], [1, 1, 2, 4, 4, 5])

    def test_union_returns_bool(self):
        uf = UnionFind(3)
        self.assertTrue(uf.union(0, 1))
        self.assertFalse(uf.union(0, 1))

    def test_groups_helper(self):
        uf = UnionFind(5)
        uf.union(0, 2)
        g = uf.groups([0, 2])
        self.assertEqual(len(g), 1)
        self.assertEqual(sorted(next(iter(g.values()))), [0, 2])


class LazyTest(unittest.TestCase):
    def test_lazy_unknown_keys(self):
        find, union, count = lazy_union_find()
        union(0, 1)
        union(3, 4)
        self.assertEqual([find(i) for i in range(6)], [1, 1, 2, 4, 4, 5])
        self.assertEqual(count(), 4)

    def test_lazy_union_returns_bool(self):
        _find, union, _c = lazy_union_find()
        self.assertTrue(union(0, 1))
        self.assertFalse(union(0, 1))


# ---- 冻结参考：迁移前的 topology.union_find（ra→rb 挂向，union 返回 None）----
def _legacy_ra_to_rb(n, edges):
    par = list(range(n))

    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[ra] = rb

    for a, b in edges:
        union(a, b)
    return [find(i) for i in range(n)]


class ExhaustiveContractTest(unittest.TestCase):
    """穷举 n≤5 的全部简单图 × 三种插入顺序：根编号逐位 + union 返回值同时钉死。

    随机图只能抽样；这条证明的是「所有边子集、所有常见顺序」上等价。
    """

    def test_all_simple_graphs_up_to_5_vertices(self):
        from tools.geometry import topology
        for n in range(0, 6):
            pairs = list(itertools.combinations(range(n), 2))
            for mask in range(1 << len(pairs)):
                edges = [pairs[k] for k in range(len(pairs)) if mask >> k & 1]
                for order in (edges, list(reversed(edges)),
                              sorted(edges, key=lambda e: (e[1], e[0]))):
                    find, union = topology.union_find(n)
                    rets = [union(a, b) for a, b in order]
                    self.assertEqual([find(i) for i in range(n)],
                                     _legacy_ra_to_rb(n, order), f"n={n} edges={order}")
                    self.assertEqual(rets, [None] * len(order), f"union 返回值变了 n={n}")

    def test_self_loops_and_duplicate_edges(self):
        from tools.geometry import topology
        e = [(0, 0), (1, 2), (1, 2), (3, 3), (2, 1), (4, 5), (5, 4)]
        find, union = topology.union_find(6)
        for a, b in e:
            union(a, b)
        self.assertEqual([find(i) for i in range(6)], _legacy_ra_to_rb(6, e))

    def test_empty_set(self):
        from tools.geometry import topology
        topology.union_find(0)          # 构造不抛（空集合没有可 find 的键）
        self.assertEqual(_legacy_ra_to_rb(0, []), [])


class ForwardingTest(unittest.TestCase):
    """漂移守卫：topology.union_find 不得再长出手写并查集（131affc 的账）。"""

    def test_no_local_union_find_loop(self):
        import inspect
        from tools.geometry import topology
        src = inspect.getsource(topology.union_find)
        self.assertIn("UnionFind", src)
        self.assertNotIn("def find", src)
        self.assertNotIn("while par", src)

    def test_root_ids_match_frozen(self):
        from tools.geometry import topology
        e = [(0, 1), (3, 4), (4, 5)]
        find, _union = topology.union_find(7)
        for a, b in e:
            _union(a, b)
        self.assertEqual([find(i) for i in range(7)], _legacy_ra_to_rb(7, e))


if __name__ == "__main__":
    unittest.main()
