# -*- coding: utf-8 -*-
"""test_saliency.py — 显著度内核的快照测试（系统 python，无 bpy）。

    python test_saliency.py

纪律：先钉死「读数对不对」，再拿去跑资产。这一层的输入全是自造的小网格，
所以任何一条 FAIL 都说明是纯函数的锅，不是资产或口径的锅。
"""
import numpy as np

from tools.geometry import saliency as sl
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

OK = FAIL = 0


def check(name, cond):
    global OK, FAIL
    if cond:
        OK += 1
        print("PASS %s" % name)
    else:
        FAIL += 1
        print("FAIL %s" % name)


# —— A. 链式图的测地场 ——
V = np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0], [3, 0, 0]], dtype=float)
E = np.array([[0, 1], [1, 2], [2, 3]])
d, par = sl.field(V, E, [0])
check("field 链式距离 = 0/1/2/3", np.allclose(d, [0, 1, 2, 3]))
check("field 父指针成链", par[3] == 2 and par[2] == 1 and par[1] == 0)
check("field 末端的 d 最大", int(np.argmax(d)) == 3)

# —— B. 局部极大：只有末端一个结构点 ——
adj = sl.build_adj(E)
mx = sl.local_maxima(d, adj, prom_min=0.001, depth_frac=0.3)
check("local_maxima 链式图只出 1 个点", len(mx) == 1 and mx[0][0] == 3)
check("local_maxima 突出度 = 3−1 = 2", abs(mx[0][2] - 2.0) < 1e-9)

# —— C. 深度阈值挡掉近端浅起伏 ——
mx2 = sl.local_maxima(d, adj, prom_min=0.001, depth_frac=1.01)   # 谁都不可能过
check("depth_frac>1 时无结构点", len(mx2) == 0)

# —— D. 突出度阈值挡掉平链 ——
flat = np.zeros(4)
md = sl.local_maxima(flat, adj, prom_min=0.001, depth_frac=0.3)
check("全平链无结构点", len(md) == 0)

# —— E. 环扩掩码 ——
mask0 = np.zeros(4, dtype=bool)
mask0[3] = True
m1 = sl.ring_mask(adj, [3], rings=1)
check("ring_mask 1 环 = {2,3}", bool(m1[2] and m1[3] and not m1[1] and not m1[0]))
m2 = sl.ring_mask(adj, [3], rings=2)
check("ring_mask 2 环 = {1,2,3}（0 不进）", bool(m2[1] and not m2[0]))

# —— F. 坏边分类：贴结构 vs 孤立 ——
bad = np.array([[2, 3], [0, 1]])
res = sl.classify_edges(bad, mask0, adj=adj, rings=1)
check("坏边 [2,3] 贴结构点 → structural", res["n_structural"] == 1 and res["structural"] == [[2, 3]])
check("坏边 [0,1] 离结构点 2 环 → noise", res["n_noise"] == 1 and res["noise"] == [[0, 1]])
check("struct_share = 0.5", abs(res["struct_share"] - 0.5) < 1e-9)
res0 = sl.classify_edges(bad, np.zeros(4, dtype=bool), adj=adj, rings=1)
check("无结构点时全部 noise", res0["n_noise"] == 2 and res0["n_structural"] == 0)

# —— G. 分裂岛：两个互不相连的三角形，都能落种 ——
V2 = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0],
               [5, 0, 0], [6, 0, 0], [5, 1, 0]], dtype=float)
E2 = np.array([[0, 1], [1, 2], [2, 0], [3, 4], [4, 5], [5, 3]])
seeds, comp = sl.seeds_by_component(V2, E2, np.array([0.0, 0.0, 0.0]))
check("seeds_by_component 两块各落种", len(seeds) >= 2 and len(set(comp.tolist())) == 2)
d2, _ = sl.field(V2, E2, seeds)
check("分裂岛两座都可达（无 1e9）", bool((d2 < 1e8).all()))

# —— H. 真实件上的指纹（有资产才跑） ——
print("OK %d 项（field/local_maxima/ring_mask/classify/seeds 边界）" % OK)
raise SystemExit(emit_rc(1 if FAIL else 0))


