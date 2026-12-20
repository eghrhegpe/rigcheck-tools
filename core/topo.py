"""拓扑原语单一实现。连通壳 / 边界边 / 非流形边 / 度数 / 环距全仓唯一来源。

约定：只吃 numpy 数组，不 import bpy，不做 object 变换（调用方给世界坐标）。
节点空间分三种，入口和语义边界不同，别混：
  顶点空间 `components(n, vertex_pairs)`
  面空间   `face_components(nf, face_pairs)` —— 只声明"节点是面"，邻接判据由调用方给
  UV 角空间 各站点自建角键后仍调 `components`，因为角键的构造与 UV 口径强绑定，不上提到本模块
邻接判据（共享边/共享顶点/UV 相等/非流形是否断开）一律由调用方决定，本模块不猜。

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


def face_components(nf, face_pairs):
    """面空间的连通分量入口。节点是面下标 [0, nf)，`face_pairs` 是调用方定义的面邻接。

    只做一件事：把「节点集合 = 面」这件事在 API 上说出来，然后原样委派 `components`。
    刻意**不**做这些（做了就是把拓扑判据偷偷写死在本模块）：
      · 不读 Mesh / 不接 bpy 对象
      · 不建边表、不推断共享边、不推断共享顶点
      · 不处理 UV 相等、不处理几何焊接
      · 不决定非流形边是否断开——两面对 `(fi, fj)` 的含义由调用方负责
    因此「共享边全重数」「只连恰好 2 面共享的边」「共享顶点」「UV 判据」都能用同一入口，
    差别只在调用方怎么造 `face_pairs`。想知道某处用的哪种口径，看它的构对代码，不看函数名。

    返回契约与 `components` 逐位相同（labels ∈ [0,k)，按块大小降序重编号；sizes 降序计数；
    dtype int64；空输入返回空数组）。本函数不改变、不补充、不校验那个契约。

    三条容易踩的语义边界：
      1) `face_pairs` 语义上是**无向**邻接：`(2,5)` 与 `(5,2)` 给出同一划分、同一 sizes。
         但 label 的**值**会随对的方向变（块的根取哪个端点、并列块按根下标排），
         实测 `[(2,5)]`→[1,2,0,3,4,0]，`[(5,2)]`→[1,3,0,2,4,0]。所以只能信划分，不能信标签。
         有向的面关系（如"朝向下游邻面"）不能用本入口表达。
      2) `nf` 就是完整节点域。`nf=5, face_pairs=[(0,1)]` 的结果是 3 块 `{[0,1],[2],[3],[4]}`——
         没被任何对引用到的面仍是独立分量，不会被丢弃。传小 `nf` 会静默切掉后面的面。
      3) labels 是分量标签，不是业务编号。同一划分换个算法就能换一套标签（UF-03，
         docs/1204）：消费者只依赖划分就走 E2，依赖旧编号必须显式重映射。

    已知调用口径（对账用，见 reports/uf_scan_2026-14/bfs_candidates.json）：
      全重数共享边  uv_topology.face_shells
      仅 2 面共享边 defect_inv._shell_count（走 trimesh，未收编；golden 上 158 壳 vs 本口径 62 壳，
                    该断开行为是本仓实测，不是 trimesh 的文档化保证，见 BFS-005 的版本记录）
    """
    return components(nf, face_pairs)


def face_islands(nf, edge_faces, face_verts):
    """按共享边求面连通岛，返回按首面下标升序的顶点集合列表（组内升序）。

    这是 `rig_parts2` 旧内联面 BFS 的共享替代入口：语义是「凡共享一条边（含非流形
    边上的多面）的面属同一岛；只共顶点不共享边不算相邻」。`edge_faces` 是每条边挂的
    面下标列表，`face_verts` 是每个面的顶点下标列表（都按面下标 0..nf-1 排列）。
    排序与旧 BFS 一致（按首次遇到的面下标升序），因此 `ctx["isl"]` 的编号与消费方
    看到的顺序不变；连通划分本身由 `face_components` 的并查集给出。
    """
    nf = int(nf)
    if nf <= 0:
        return []
    pairs = []
    for fs in edge_faces:
        fs = [int(f) for f in fs]
        if len(fs) >= 2:
            f0 = fs[0]
            for f in fs[1:]:
                if f != f0:
                    pairs.append((f0, f))
    labels, _sizes = face_components(nf, pairs)
    groups = {}
    first = {}
    for fi in range(nf):
        lab = int(labels[fi])
        if lab not in groups:
            groups[lab] = set()
            first[lab] = fi
        groups[lab].update(int(v) for v in face_verts[fi])
    return [sorted(groups[lab]) for lab in sorted(groups, key=first.__getitem__)]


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


def vertex_link_stats(faces, nv=None):
    """每个顶点的 **link（一环邻域）** 形态——非流形顶点的唯一判据来源（矩阵 L0-06）。

    口径：把过 v 的面摊成一张图——
      节点 = v 的邻居顶点（不含 v）
      边   = 每个过 v 的多边形，取「去掉 v 之后」的边界路径（三角 1 条、四边 2 条、n 边 n−1 条）
    流形条件：link **连通**且每个节点 **degree ≤ 2**：
      · 闭合环（degree 全 2）  = 内部流形点
      · 开放链（两个 degree 1）= 边界流形点
      · 多个连通块（comp ≥ 2）  = 面扇断裂：两个面扇只在 v 处相接（真正的 bowtie vertex）
      · 某节点 degree ≥ 3      = link 在该邻居处**分叉**（书脊式三面共边、共点多扇）

    **不要**用「过 v 的面之间共享边就相邻」的面图来判：三张面共一条边时，面图是个三角环
    （每个面节点 degree 都是 2，看着完全正常），真正的分叉出现在那根边的**另一个端点**上，
    只有 link 图能看见。这是 2026-12-15 设计时踩过的坑，写在这里免得后人再想一遍。

    退化面（同一个面里 v 出现两次）不参与该顶点的 link 构造，只在 `dup_face_at_vertex` 计数，
    否则会把「面自身退化」算成「顶点拓扑坏」。

    返回 dict（全部是长度 nv 的 int64 数组，除最后一项）：
      link_components  连通块数（0 = 孤立顶点，没有面）
      link_max_degree  link 上最大节点度（>2 即分叉）
      link_edges       link 的边数（诊断用，闭合环 = 节点数）
      fan_faces        过该顶点的有效面数
      dup_face_at_vertex  该顶点上「自身退化」的面出现次数（标量）
    """
    faces = [list(p) for p in faces]
    n = int(nv) if nv is not None else (1 + max((max(p) for p in faces if p), default=-1))
    inc = {}
    for fi, poly in enumerate(faces):
        k = len(poly)
        for i in range(k):
            inc.setdefault(int(poly[i]), []).append((fi, i, poly))

    link_comp = _np.zeros(n, dtype=_np.int64)
    link_deg = _np.zeros(n, dtype=_np.int64)
    link_edges = _np.zeros(n, dtype=_np.int64)
    fan_faces = _np.zeros(n, dtype=_np.int64)
    dup_faces = 0

    for v, items in inc.items():
        adj = {}
        used = 0
        for _fi, i, poly in items:
            if poly.count(v) > 1:
                dup_faces += 1          # 面自身绕了两圈，不是顶点的拓扑问题
                continue
            used += 1
            seq = poly[i + 1:] + poly[:i]      # 从 v 的下一个顶点绕回到 v 的前一个
            for a, b in zip(seq, seq[1:]):
                if a == b:
                    continue
                adj.setdefault(a, set()).add(b)
                adj.setdefault(b, set()).add(a)
        fan_faces[v] = used
        if not adj:
            continue
        seen = set()
        comps = 0
        for s0 in adj:
            if s0 in seen:
                continue
            comps += 1
            stack = [s0]
            seen.add(s0)
            while stack:
                x = stack.pop()
                for y in adj[x]:
                    if y not in seen:
                        seen.add(y)
                        stack.append(y)
        link_comp[v] = comps
        link_deg[v] = max(len(s) for s in adj.values())
        link_edges[v] = sum(len(s) for s in adj.values()) // 2

    return {"link_components": link_comp, "link_max_degree": link_deg,
            "link_edges": link_edges, "fan_faces": fan_faces,
            "dup_face_at_vertex": int(dup_faces)}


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
