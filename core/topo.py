"""拓扑原语单一实现。连通壳 / 边界边 / 非流形边 / 度数 / 环距全仓唯一来源。

约定：只吃 numpy 数组，不 import bpy，不做 object 变换（调用方给世界坐标）。
`components(n, edges)` 的节点空间由调用方决定：顶点、面、UV 角都可以，只要 edges 与节点同域
（面空间传 (fi, fj) 对即得面壳，见 uv_topology.face_shells、uv_area_budget）。

收编进度，2026-12-14 盘上核对（改这份清单前先重扫，别凭记忆）：
  已委派   component_audit.components、bone_inside.island_of_faces（经 mesh_topo.component_labels）
  面空间   已迁 uv_topology.face_shells、uv_area_budget 两段；仍自写 BFS 的有
           head_split.face_shells、asset_contract.islands_of、fix_tiny_islands.island_faces
  顶点空间 body_metrics.islands 自写 BFS
  口径差   defect_inv._shell_count 借 trimesh.graph，只连"恰好 2 面共享"的边，
           非流形边处断开：同件 golden 它为 158 壳，本模块口径为 62 壳。不是重复实现，别顺手合并。
  未收编清单与证据见 reports/uf_scan_2026-14/bfs_candidates.json（BFS-001~005）。

术语：
  壳(shell)    = 通过边连通的顶点集合，即连通分量
  边界边        = 只被 1 个面使用的边（开口）
  非流形边      = 被 ≥3 个面使用的边（三面共边，抬权重必撕）
  环距(ring)    = 某一高程带内边长的中位数，代表这一带的网格可分辨尺度
"""
from __future__ import annotations

import numpy as _np


def components(n, edges):
    """并查集求连通分量。返回 (labels, sizes)，labels ∈ [0, k)，按壳体积从大到小重编号。"""
    n = int(n)
    # set/frozenset 不能直接 np.asarray（TypeError: ... not 'set'，rigfit 读数踩过）。
    # 排序只为了跨调用稳定，并查集结果与顺序无关。
    if isinstance(edges, (set, frozenset)):
        edges = sorted(tuple(e) for e in edges)
    uf = UnionFind(n)
    for a, b in _np.asarray(edges, dtype=_np.int64).reshape(-1, 2):
        uf.union(int(a), int(b))
    roots = _np.array([uf.find(i) for i in range(n)], dtype=_np.int64)
    uniq, inv, cnt = _np.unique(roots, return_inverse=True, return_counts=True)
    order = _np.argsort(-cnt)
    remap = _np.empty(len(uniq), dtype=_np.int64)
    remap[order] = _np.arange(len(uniq))
    labels = remap[inv]
    sizes = cnt[order]
    return labels, sizes


def face_edge_counts(faces):
    """每条边被几个面共用。返回 (edges_unique[N,2] 升序, counts[N])。"""
    # 面可能是 (N,k) 定长数组，也可能是 ragged（同一网格混三角/四边），一律逐面迭代
    acc = {}
    for poly in faces:
        k = len(poly)
        for i in range(k):
            a, b = int(poly[i]), int(poly[(i + 1) % k])
            key = (a, b) if a < b else (b, a)
            acc[key] = acc.get(key, 0) + 1
    if not acc:
        return _np.zeros((0, 2), dtype=_np.int64), _np.zeros(0, dtype=_np.int64)
    keys = sorted(acc)
    E = _np.array(keys, dtype=_np.int64)
    C = _np.array([acc[k] for k in keys], dtype=_np.int64)
    return E, C


def boundary_edges(faces):
    """开口边（被 1 个面使用）。返回 E[b,2]。"""
    E, C = face_edge_counts(faces)
    return E[C == 1]


def nonmanifold_edges(faces):
    """非流形边（被 ≥3 个面使用）。返回 E[m,2]。"""
    E, C = face_edge_counts(faces)
    return E[C >= 3]


def valence(n, edges):
    """每顶点度数。返回长度 n 的 int 数组。"""
    e = _np.asarray(edges, dtype=_np.int64).reshape(-1, 2)
    out = _np.zeros(int(n), dtype=_np.int64)
    _np.add.at(out, e[:, 0], 1)
    _np.add.at(out, e[:, 1], 1)
    return out


def edge_lengths(co, edges):
    """边长数组（唯一实现：core.metrics.edge_lengths）。本函数保留"先升 float64"的旧口径。"""
    from core.metrics import edge_lengths as _el
    return _el(co, edges, dtype=_np.float64)


def band_ring(co, edges, lo, hi, axis=2):
    """高程带 [lo,hi]（闭合区间，单位为 co 的单位）内的边长中位数，即该带环距。

    只统计两端都在带内的边，避免跨带长边把读数抬高。
    """
    co = _np.asarray(co, dtype=_np.float64)
    e = _np.asarray(edges, dtype=_np.int64).reshape(-1, 2)
    z0, z1 = co[e[:, 0], axis], co[e[:, 1], axis]
    m = (z0 >= lo) & (z0 <= hi) & (z1 >= lo) & (z1 <= hi)
    if not m.any():
        return None, 0
    L = _np.linalg.norm(co[e[m, 0]] - co[e[m, 1]], axis=1)
    return float(_np.median(L)), int(m.sum())


def wjump(wa, wb):
    """两顶点的权重 L1 距离的一半（0=同分布，1=完全不相交）。"""
    keys = set(wa) | set(wb)
    return 0.5 * sum(abs(wa.get(k, 0.0) - wb.get(k, 0.0)) for k in keys)


def band_capacity(ring_mm, disp_mm=40.0, target_mm=3.69):
    """把一个环距变成「可容纳的过渡带宽」。

    抬脚 disp_mm 时，相邻顶点的位移差 ≈ disp * 权重差；要让边长变化 ≤ target_mm，
    权重要在 band 宽度内从 0 走到 1，故 band ≥ ring / (target/disp)。
    返回 dict：需多宽、以及该宽度相当于几个环。
    """
    if not ring_mm:
        return None
    need = ring_mm * disp_mm / target_mm
    return {"ring_mm": round(float(ring_mm), 2), "need_band_mm": round(float(need), 1),
            "rings": round(float(need / ring_mm), 2)}


def dilate_mask(mask):
    """6 邻域膨胀一格（体素掩码，bool (X,Y,Z) 或任意 3 维）。

    只膨胀不腐蚀：体素绑定里这一格是"给薄壁留安全边"，收边界会重新开洞。
    """
    out = mask.copy()
    out[1:, :, :] |= mask[:-1, :, :]
    out[:-1, :, :] |= mask[1:, :, :]
    out[:, 1:, :] |= mask[:, :-1, :]
    out[:, :-1, :] |= mask[:, 1:, :]
    out[:, :, 1:] |= mask[:, :, :-1]
    out[:, :, :-1] |= mask[:, :, 1:]
    return out


def uf_find(parent, x):
    """路径减半的找根（列表式 API，供只持有 parent 列表的旧调用方用）。"""
    while parent[x] != x:
        parent[x] = parent[parent[x]]
        x = parent[x]
    return x


def uf_union(parent, a, b):
    """把 rb 挂到 ra（不按秩，与全仓历史行为一致，保证根编号可逐位复现）。"""
    ra, rb = uf_find(parent, a), uf_find(parent, b)
    if ra != rb:
        parent[rb] = ra


class UnionFind:
    """已知键 0..n-1 的并查集（路径减半）。

    存在的理由不止去重：`quad_seam.py` 曾两次重赋模块级 `parent`，
    而 `find` 读的是那个全局变量 —— 第二段跑起来时第一段的延迟调用会串到错的 parent。
    用实例把作用域收进对象，这类隐式状态就消失了。

    `root_of_a`：根编号挂哪个方向。
      - False（默认，与 `uf_union` / `components` 一致）：`parent[rb] = ra`
      - True（与 `mesh_topo.lazy/list` 与 `topology.union_find` 一致）：`parent[ra] = rb`
    两者连通块完全相同，只有根编号不同。**迁移时不要为了"统一"随手改它**：
    旧调用方若把 root 当键打印，读数会整片变。
    """

    __slots__ = ("p", "root_of_a")

    def __init__(self, n, root_of_a=False):
        self.p = list(range(n))
        self.root_of_a = root_of_a

    def find(self, x):
        p = self.p
        while p[x] != x:
            p[x] = p[p[x]]
            x = p[x]
        return x

    def union(self, a, b):
        """合并；返回是否真的合并了（旧调用方依赖这个布尔）。"""
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        if self.root_of_a:
            self.p[ra] = rb
        else:
            self.p[rb] = ra
        return True

    def pair(self):
        """`(find, union)` 二元组，给「解包成两个函数」的老调用方。"""
        return self.find, self.union

    def count(self):
        """连通块个数。"""
        return len({self.find(k) for k in range(len(self.p))})

    def groups(self, keys=None):
        """→ {root: [成员…]}；keys 给定时只收这些键（顺序保持传入顺序）。"""
        out = {}
        for k in (range(len(self.p)) if keys is None else keys):
            out.setdefault(self.find(k), []).append(k)
        return out


def lazy_union_find():
    """未知键集合的并查集：键是边扫边建的（UV 角键、面角索引）。

    返回 `(find, union, count)`；`union` 返回是否真的合并，`count()` 是连通块数
    —— 旧代码里那句 `len({find(x) for x in parent})`。
    """
    parent = {}

    def find(a):
        parent.setdefault(a, a)
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb
        return ra != rb

    def count():
        return len({find(k) for k in parent})

    return find, union, count


def components_map(n, edges):
    """连通分量 → {分量代表: [顶点编号]}。`components` 的字典视图。

    代表元是 `components` 重编号后的整数，**不保证等于分量内最小顶点编号**——
    调用方只按「哪些顶点在一块」使用，不解读代表元含义。返回普通 dict（不是
    defaultdict），缺键应当 KeyError 而不是悄悄建空表。

    收编动机：hair_bind / hair_bind2 / hair_lock 三个脚本里手写了 5 份
    union-find（parent/find + 两次循环填 comp），与 `components` 逐位等价。
    """
    labels, _ = components(n, edges)
    out = {}
    for i, lab in enumerate(labels):
        out.setdefault(int(lab), []).append(i)
    return out
