"""core/topo 的负控 + 交叉验算：合成网格断言 + 与既有 islands 实现比对。

用法: python3 _rigcheck/tests/test_topo.py
（纯 numpy，不启 blender；约 1s）
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from core import topo  # noqa: E402
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAIL = []


def ck(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not cond:
        FAIL.append(name)


# ---- 夹具 1：两个分离的四面体 + 一个开口三角片 ----
# 四面体 A：顶点 0-3，六个面
A = [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)]
# 四面体 B：顶点 4-7
B = [(4, 6, 5), (4, 5, 7), (4, 7, 6), (5, 6, 7)]
# 开口片：顶点 8,9,10 一个三角
C = [(8, 9, 10)]
faces = np.array(A + B + C, dtype=np.int64)
n = 11
E = np.array([[f[i], f[(i + 1) % 3]] for f in faces for i in range(3)], dtype=np.int64)
E = np.unique(np.sort(E, axis=1), axis=0)

labels, sizes = topo.components(n, E)
ck("壳数=3（两四面体+一开口片）", len(sizes) == 3, f"sizes={sizes.tolist()}")
ck("最大壳 4 顶点", int(sizes[0]) == 4, f"sizes={sizes.tolist()}")

bd = topo.boundary_edges(faces)
ck("开口边=3（开口片三条）", len(bd) == 3, f"n={len(bd)}")
ck("开口边都在 8/9/10 上", set(bd.ravel().tolist()) == {8, 9, 10}, str(bd.tolist()))

nm = topo.nonmanifold_edges(faces)
ck("非流形边=0", len(nm) == 0, f"n={len(nm)}")

val = topo.valence(n, E)
ck("四面体顶点度数=3", int(val[0]) == 3 and int(val[4]) == 3, f"{val[:5].tolist()}")
ck("开口片顶点度数=2", int(val[8]) == 2, f"{val[8:].tolist()}")

# ---- 混合面型（三角+四边）必须不炸，且边界边计数正确 ----
quads = [(0, 1, 2, 3), (4, 5, 6, 7), (8, 9, 10)]
ck("混合面型：11 条边全为边界", len(topo.boundary_edges(quads)) == 11,
   f"n={len(topo.boundary_edges(quads))}")
ck("混合面型：壳数=3", len(topo.components(11, np.array(
    [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[8,9],[9,10],[10,8]]))[1]) == 3)

# ---- 负控：三面共边必须判非流形 ----
f2 = np.array([(0, 1, 2), (0, 1, 3), (0, 1, 4)], dtype=np.int64)
ck("负控：三面共边 → 非流形=1", len(topo.nonmanifold_edges(f2)) == 1)

# ---- 环距：手算断言 ----
co = np.zeros((4, 3))
co[0] = [0, 0, 0]
co[1] = [0.010, 0, 0]      # 10mm
co[2] = [0, 0.020, 0]      # 20mm
co[3] = [0, 0, 0.030]      # 30mm
E3 = np.array([[0, 1], [0, 2], [0, 3]])
ring, cnt = topo.band_ring(co, E3, -1, 1)
ck("环距中位=20mm", abs(ring - 0.020) < 1e-9, f"ring={ring} n={cnt}")

cap = topo.band_capacity(12.5, 40.0, 3.69)
ck("12.5mm 环距需 ≥135mm 带宽", cap["need_band_mm"] >= 135.0, str(cap))
ck("等价 10.8 个环", abs(cap["rings"] - 10.8) < 0.1, str(cap["rings"]))

# ---- 交叉验算：与 body_metrics.islands 的口径一致（同一并查集结果）----
def islands_bfs(nn, ee):
    adj = {}
    for a, b in ee:
        adj.setdefault(int(a), []).append(int(b))
        adj.setdefault(int(b), []).append(int(a))
    seen, out = set(), []
    for i in range(nn):
        if i in seen:
            continue
        st, comp = [i], []
        seen.add(i)
        while st:
            v = st.pop()
            comp.append(v)
            for w in adj.get(v, ()):
                if w not in seen:
                    seen.add(w)
                    st.append(w)
        out.append(sorted(comp))
    return out


bfs = sorted(islands_bfs(n, E), key=len)
uf = {}
for i, lb in enumerate(labels.tolist()):
    uf.setdefault(lb, []).append(i)
uf = sorted(uf.values(), key=len)
ck("并查集与 BFS 分区逐壳一致", [len(x) for x in uf] == [len(x) for x in bfs])

# ---- rigcheck_util.components 的 id 口径：按壳内最小顶点下标升序，不是按壳体积 ----
# core.topo.components 按壳体积降序重编号；rigcheck_util 的历史口径是「逐顶点 find，
# 首次出现即编号」。两者连通块相同、ids 不同，直接透传会让 defect_export 的 JSON 整片变。
# 判别夹具：唯一一条边 (5,6)，壳 (5,6) 体积最大但下标最靠后 ——
#   历史口径 → [0,1,2,3,4,5,5]；若直接透传 core 标签 → [1,2,3,4,5,0,0]。
from rigcheck_util import components as ru_components  # noqa: E402

ids, ncomp = ru_components(7, [(5, 6)])
ck("rigcheck_util.components id 按最小顶点下标编号", ids.tolist() == [0, 1, 2, 3, 4, 5, 5], f"ids={ids.tolist()}")
ck("rigcheck_util.components 块数=6", ncomp == 6, f"n={ncomp}")
ck("rigcheck_util.components dtype=int32", ids.dtype == np.int32, str(ids.dtype))
ids0, n0 = ru_components(0, [])
ck("rigcheck_util.components 空网格=0 块", n0 == 0 and ids0.size == 0, f"n={n0}")

# 漂移守卫：共享层包装里不能再长出第二份算法（docs/1204「包一层」的边界）
import inspect  # noqa: E402

_src = inspect.getsource(ru_components)
ck("rigcheck_util.components 无手写并查集循环", "def find" not in _src and "while parent" not in _src)
ck("rigcheck_util.components 委托 core.topo", "_topo_components" in _src, "")

# ---- face_components：面空间具名入口，只声明节点空间，不替调用方决定邻接判据 ----
# 契约要求：与 components 逐位相同（labels/sizes 的值、dtype、shape、块序、孤立节点、空输入）。
# 这里测的是「委派没有偷偷加语义」；邻接怎么造（共享边/共享顶点/非流形是否断）不在本函数的
# 责任范围，放到下面两个构对用例里，由调用方口径各自的夹具断言。
fc = topo.face_components

rng_fc = np.random.default_rng(20261214)
for t in range(120):
    nf = int(rng_fc.integers(0, 40))
    m = int(rng_fc.integers(0, 60))
    pr = (rng_fc.integers(0, nf, size=(m, 2)).astype(np.int64).reshape(-1, 2) if nf else [])
    la, sa = topo.components(nf, pr)
    lb, sb = fc(nf, pr)
    same = (np.array_equal(la, lb) and np.array_equal(sa, sb)
            and la.dtype == lb.dtype and sa.dtype == sb.dtype
            and la.shape == lb.shape and sb.shape == sa.shape)
    if not same:
        ck(f"face_components 与 components 逐位一致 #{t}", False, f"nf={nf} m={m}")
        break
else:
    ck("face_components 与 components 逐位一致（120 组随机）", True)

# 空输入：nf=0 与 nf>0 无邻接对，都要与 components 同形同 dtype
l0, s0 = fc(0, [])
ck("face_components 空图返回空数组", l0.size == 0 and s0.size == 0
   and l0.dtype == np.int64 and s0.dtype == np.int64, f"{l0.shape}/{s0.shape}")
l_iso, s_iso = fc(5, [])
ck("face_components 全孤立面=5 块，标签按块大小降序退化", s_iso.tolist() == [1, 1, 1, 1, 1]
   and l_iso.tolist() == [0, 1, 2, 3, 4], f"{l_iso.tolist()}")

# 重复邻接对 / 自环：并查集应无副作用（不重复计数、不自增块）。
# 只断划分与块大小，不断标签值——大小并列时标签序由根下标决定，那是实现细节（UF-03）。
pr_dup = [(0, 1), (0, 1), (1, 0), (2, 2), (3, 4)]
l_d, s_d = fc(5, pr_dup)
_g = {}
for _i, _lb in enumerate(l_d.tolist()):
    _g.setdefault(_lb, []).append(_i)
ck("face_components 重复对/自环不改划分",
   sorted(_g.values()) == [[0, 1], [2], [3, 4]] and s_d.tolist() == [2, 2, 1],
   f"{sorted(_g.values())}/{s_d.tolist()}")

# 非流形：三面共享一条边。入口本身两种口径都能表达，差别在调用方给的 face_pairs。
# 三张面 (a,b,c) 共用边 a-b；全重数口径给 2 条连接 → 1 块；只连 2 面口径给 1 条连接 → 2 块。
pairs_all = [(0, 1), (0, 2), (1, 2)]
pairs_man = [(0, 1)]
la_, sa_ = fc(3, pairs_all)
lm_, sm_ = fc(3, pairs_man)
ck("face_components 全重数构对=1 块", sa_.tolist() == [3], str(sa_.tolist()))
ck("face_components 仅两面构对=2 块（非流形处断开）", sm_.tolist() == [2, 1], str(sm_.tolist()))

# 边界 1：face_pairs 语义上无向——(2,5) 与 (5,2) 的**划分**与 sizes 必须相同。
# 但 label 值会变：块的根取哪个端点取决于对的方向，并列块按根下标排，
# 实测 [(2,5)] → [1,2,0,3,4,0]，[(5,2)] → [1,3,0,2,4,0]。所以只断划分，不断标签。
def _part(labels):
    g = {}
    for i, lb in enumerate(labels.tolist()):
        g.setdefault(lb, []).append(i)
    return sorted(g.values())


_l_ab, _s_ab = fc(6, [(2, 5)])
_l_ba, _s_ba = fc(6, [(5, 2)])
ck("face_components 邻接对无向（划分与 sizes 相同）",
   _part(_l_ab) == _part(_l_ba) == [[0], [1], [2, 5], [3], [4]]
   and np.array_equal(_s_ab, _s_ba), f"{_s_ab.tolist()}")
ck("face_components 对的方向会改 label 值（故 label 不可当业务编号）",
   _l_ab.tolist() != _l_ba.tolist(), f"{_l_ab.tolist()} vs {_l_ba.tolist()}")

# 边界 2：nf 是完整节点域，没被任何对引用到的面仍是独立分量
_l_dom, _s_dom = fc(5, [(0, 1)])
_dom = {}
for _i, _lb in enumerate(_l_dom.tolist()):
    _dom.setdefault(_lb, []).append(_i)
ck("face_components nf 之外的孤立面不丢（nf=5, 一对）",
   sorted(_dom.values()) == [[0, 1], [2], [3], [4]] and _s_dom.tolist() == [2, 1, 1, 1],
   f"{sorted(_dom.values())}")
# 反证：传小 nf 会静默切掉后面的面（不会报错，所以 nf 必须由调用方给准）
_l_cut, _s_cut = fc(2, [(0, 1)])
ck("face_components 小 nf 静默截断（不报错，靠调用方给准）",
   _s_cut.tolist() == [2] and _l_cut.shape == (2,), str(_s_cut.tolist()))

# 边界 3：label 不是业务编号，也不是首见序——面 0 是最小下标，标签却是 1（UF-03）
ck("face_components label 不是首见序（当前实现：按块大小+根下标）",
   int(_l_ab[0]) != 0 and int(_l_ab[2]) == 0,
   f"面0→{int(_l_ab[0])}，面2→{int(_l_ab[2])}，面5→{int(_l_ab[5])}")

# 漂移守卫：具名入口不能再长出第二份算法
_src_fc = inspect.getsource(fc)
ck("face_components 无手写并查集循环", "def find" not in _src_fc and "while " not in _src_fc)
ck("face_components 直接委派 components", "return components(" in _src_fc, "")

print(("ALL PASS" if not FAIL else "FAILED: " + ", ".join(FAIL)))
raise SystemExit(emit_rc(1 if FAIL else 0))
