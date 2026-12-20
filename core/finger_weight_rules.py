# -*- coding: utf-8 -*-
"""finger_weight_rules.py — 指骨串权重的纯判据（L0，无 bpy，可裸 python 单测）。

从 tools/weight/weight_cross.py 抽出：指骨命名、同链/跨链分类、测地距离与 PASS/FAIL 判词。
bpy 扫描/处置入口仍留在 tools/weight/weight_cross.py；跨域调用方依赖本模块而非整个工具脚本。
"""
import numpy as np

def is_finger(name, side="R"):
    """`DEF-f3.02.R` / `DEF-thumb.01.R` 是真指骨；`DEF-forearm.R` 不算。"""
    if not name.endswith("." + side):
        return False
    stem = name.split(".")[0]
    if stem == "DEF-thumb":
        return True
    return stem.startswith("DEF-f") and stem[5:6].isdigit()


def same_chain(a, b):
    """同一条指链（只差一节号）→ 分带重叠，不算串。"""
    return a.split(".")[0] == b.split(".")[0]


def classify(dom, near, d_own, d_near, margin=0.003):
    """ok / same（同链邻节）/ cross（跨链抢权重）/ none（无主导骨）。"""
    if dom is None or near is None:
        return "none"
    if dom == near:
        return "ok"
    if same_chain(dom, near):
        return "same"
    return "cross" if (d_own - d_near) > margin else "ok"


def judgeable(name, suffixes=(".02", ".03")):
    """只判指中以后的段；`.01`（指基）与掌缘退出判定（几何代理在那儿不可靠）。"""
    if name is None:
        return False
    for suf in suffixes:
        if ("." + suf.strip(".") + ".") in name:
            return True
    return False


def geo_dijkstra(n_vert, edges, seeds, coords):
    """多源 Dijkstra（返回每个顶点到最近种子的测地距离；不可达 = inf）。"""
    import heapq
    nb = [[] for _ in range(n_vert)]
    for a, b in edges:
        d = float(np.linalg.norm(coords[a] - coords[b]))
        nb[a].append((b, d))
        nb[b].append((a, d))
    dist = np.full(n_vert, np.inf)
    h = []
    for s in seeds:
        dist[s] = 0.0
        h.append((0.0, s))
    heapq.heapify(h)
    while h:
        d, u = heapq.heappop(h)
        if d > dist[u] + 1e-12:
            continue
        for v, w in nb[u]:
            nd = d + w
            if nd < dist[v] - 1e-12:
                dist[v] = nd
                heapq.heappush(h, (nd, v))
    return dist


from core import limits as LIM  # noqa: E402  判据外置：界在 criteria/weight_cross.json

_STEP_P95_MAX = LIM.param("weight_cross", "step_p95_max")   # 界外置（2026-12-12），默认值不再写死在签名里
_FAM_W_MIN = LIM.param("weight_cross", "fam_w_min")


def verdict(n_cross, step_p95=None, step_p95_max=None):
    """跨链串点 0 且台阶 p95 不超线 → PASS；有串点 → FAIL。"""
    step_p95_max = _STEP_P95_MAX if step_p95_max is None else step_p95_max
    if not n_cross and (step_p95 is None or step_p95 <= step_p95_max):
        return "PASS"
    return "FAIL"



