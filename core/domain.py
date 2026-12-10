"""手部域的手工隔离（§二十.146 修法）：连通块 + 离体判据。

为什么需要：Body 是单个 mesh，里面同时有皮肤、发束、裙摆（Tripo 按材质切成 48–50 个连通块），
骨链在躯干内部，最近的网格常常是发束/裙摆，纯几何圆锥必选错对象。

做法：
  1. union-find 求连通块；
  2. 沿掌轴取若干采样点，选"到这些采样点中位距离最小"的连通块作为手部块（限定前 N 大块）；
  3. 域 = 该块 ∩ 圆柱（轴/尺度沿用 MASK-v2）；
  4. 离体判据：骨 head 到该块最近顶点距离 > OFFBODY_MM 直接判 UNREACHABLE。
"""
from mathutils import Vector

OFFBODY_MM = 30.0
TOPK = 12


def components(me):
    n = len(me.vertices)
    par = list(range(n))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for e in me.edges:
        a, b = e.vertices
        ra, rb = find(a), find(b)
        if ra != rb:
            par[rb] = ra
    out = {}
    for i in range(n):
        out.setdefault(find(i), []).append(i)
    return out


def _sample(pts, k=80):
    if len(pts) <= k:
        return pts
    stride = len(pts) // k
    return pts[::stride]


def pick_hand_component(co, comps, samples, topk=TOPK):
    """返回 (root, median_mm, size)；只在最大的 topk 块里挑。"""
    best = None
    ordered = sorted(comps.items(), key=lambda kv: -len(kv[1]))[:topk]
    for root, idx in ordered:
        pts = _sample([co[i] for i in idx])
        ds = sorted(min((p - s).length for p in pts) for s in samples)
        med = ds[len(ds) // 2] * 1000.0
        if best is None or med < best[1]:
            best = (root, med, len(idx))
    return best


def reach_mm(co, comp_idx, seg_specs, k=6):
    """骨段上任一点到该块最近顶点的最小距离（mm）。seg_specs: [(a,b), ...]"""
    pts = _sample([co[i] for i in comp_idx], 200)
    worst = 0.0
    for a, b in seg_specs:
        for t in (0.0, 0.25, 0.5, 0.75, 1.0):
            s = a.lerp(b, t)
            d = min((p - s).length for p in pts) * 1000.0
            world = s
            if d > worst:
                worst = d
    return worst


def hand_domain(co, comp_idx, fr, tmin=0.15, rtol=0.55):
    """域 = 手部块 ∩ 圆柱（fr 来自 MASK-v2 的 palm_frame_v2）。"""
    if not fr:
        return []
    o, u, Lp = fr["origin"], fr["u"], fr["Lpalm"]
    keep = []
    for i in comp_idx:
        d = co[i] - o
        tc = d.dot(u)
        if not (tmin * Lp <= tc <= 1.0 * Lp):
            continue
        if (d - u * tc).length <= rtol * Lp:
            keep.append(i)
    return keep


def verdict(reach, dom_n, min_dom=30):
    if reach > OFFBODY_MM:
        return "RIG_UNREACHABLE"
    if dom_n < min_dom:
        return "DOMAIN_EMPTY"
    return "DOMAIN_OK"
