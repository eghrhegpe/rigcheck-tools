"""UV 岛切分（唯一实现，禁止再写第二份 union-find）。

为什么需要它：这类 Tripo 件没有裸皮肤手臂，**袖子本身就是手臂表面**，且袖与躯干
在肩部焊成同一连通块。连通块只分得出掌，UV 岛才分得开袖（§二十.154 / .155）。

对外：
    fr = frames(pts)                  # up/lat/dep 轴、H、lo、clat
    lst = islands(me, M)              # [(id, verts, dmin, dmax, vmin, vmax, vthick, side, cen, n)]
    lst = pick(lst, "L07,R08")        # 显式点选 → 记录 by="explicit"
    lst, src = auto_select(lst)       # 阈值兜底 → by="threshold"，并给出疑点

设计要点：
  * id 稳定：按 side 分组、组内按顶点数降序编号（L01 = 左侧最大岛）。
  * id 是人类可报的字符串，可直接写进 CLI（--island L07,R08）。
  * 阈值兜底必须同时给出 confidence；不做静默通过。
"""
from collections import defaultdict
from mathutils import Vector


def frames(pts):
    spans = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
    up = max(range(3), key=lambda i: spans[i])
    rest = [i for i in range(3) if i != up]
    lat = max(rest, key=lambda i: spans[i])
    dep = [i for i in range(3) if i not in (up, lat)][0]
    return dict(spans=spans, up=up, lat=lat, dep=dep,
                H=spans[up], lo=min(p[up] for p in pts),
                clat=(max(p[lat] for p in pts) + min(p[lat] for p in pts)) / 2)


def _raw_islands(me):
    uv = me.uv_layers[0].data if me.uv_layers else None
    if uv is None:
        raise RuntimeError("NO_UV_LAYER")
    key, parent = {}, []

    def kof(vi, u, v):
        k = (vi, round(u, 4), round(v, 4))
        if k not in key:
            key[k] = len(key)
        return key[k]

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for poly in me.polygons:
        ks = [kof(me.loops[li].vertex_index, uv[li].uv[0], uv[li].uv[1])
              for li in poly.loop_indices]
        if len(parent) < len(key):
            parent.extend(range(len(parent), len(key)))
        r0 = None
        for k in ks:
            r = find(k)
            if r0 is None:
                r0 = r
            elif r != r0:
                parent[r] = r0
                r0 = find(r0)
    if len(parent) < len(key):
        parent.extend(range(len(parent), len(key)))
    isl = defaultdict(set)
    for k, i in key.items():
        isl[find(i)].add(k[0])
    return isl


def islands(me, M=None):
    pts = [(M @ v.co) if M is not None else v.co.copy() for v in me.vertices]
    fr = frames(pts)
    up, lat, dep, H, lo, clat = fr["up"], fr["lat"], fr["dep"], fr["H"], fr["lo"], fr["clat"]
    rows = []
    for root, vs in _raw_islands(me).items():
        ps = [pts[i] for i in vs]
        dmin = min(abs((q[lat] - clat) / H) for q in ps)
        dmax = max(abs((q[lat] - clat) / H) for q in ps)
        vmin = min((q[up] - lo) / H for q in ps)
        vmax = max((q[up] - lo) / H for q in ps)
        cd = sum((q[lat] - clat) for q in ps) / len(ps)
        rows.append(dict(root=root, verts=vs, n=len(vs),
                         dmin=round(dmin, 4), dmax=round(dmax, 4),
                         vmin=round(vmin, 4), vmax=round(vmax, 4),
                         vthick=round(vmax - vmin, 4),
                         side="L" if cd > 0 else "R",
                         cen=(sum(q[lat] for q in ps) / len(ps),
                              sum(q[dep] for q in ps) / len(ps))))
    by = defaultdict(list)
    for r in rows:
        by[r["side"]].append(r)
    out = []
    for side, lst in by.items():
        lst.sort(key=lambda r: (-r["n"], r["root"]))
        for i, r in enumerate(lst, 1):
            r["id"] = "%s%02d" % (side, i)
            out.append(r)
    out.sort(key=lambda r: (-r["n"], r["id"]))
    return out, fr


def guess_roles(lst):
    """几何猜角色，仅作提示，不当作结论。返回 {id: role}。"""
    g = {}
    for r in lst:
        vc = (r["vmin"] + r["vmax"]) / 2
        if r["dmin"] < 0.13 and 0.22 < r["dmax"] < 0.36 and r["vthick"] < 0.12 and 0.68 <= vc <= 0.88:
            g[r["id"]] = "sleeve?"
        elif r["dmin"] > 0.28 and r["dmax"] > 0.40 and r["vthick"] < 0.06:
            g[r["id"]] = "hand?"
    return g


def auto_select(lst):
    """阈值兜底。返回 (sleeves, hands, warn_list)。warn 非空即不该静默使用。"""
    sl = [r for r in lst if r["dmin"] < 0.13 and 0.22 < r["dmax"] < 0.36
          and r["vthick"] < 0.12 and 0.68 <= (r["vmin"] + r["vmax"]) / 2 <= 0.88]
    hd = [r for r in lst if r["dmin"] > 0.28 and r["dmax"] > 0.40 and r["vthick"] < 0.06]
    warn = []
    for side in ("L", "R"):
        a = [r for r in sl if r["side"] == side]
        b = [r for r in hd if r["side"] == side]
        if not a:
            warn.append("%s/NO_SLEEVE_MATCH" % side)
        elif len(a) > 1:
            warn.append("%s/MULTI_SLEEVE(%s)" % (side, ",".join(r["id"] for r in a)))
        if not b:
            warn.append("%s/NO_HAND_MATCH" % side)
        if a and b:
            gap = min(r["dmin"] for r in b) - max(r["dmax"] for r in a)
            if gap > 0.02:
                warn.append("%s/CUFF_GAP_%.0fmm" % (side, gap * 1000))
    return sl, hd, warn


def pick(lst, spec):
    """按 'L07,R08' 或 'L07:11,R08' 显式点选。返回 (chosen, missing)。"""
    idx = {r["id"]: r for r in lst}
    chosen, missing = [], []
    for tok in [t.strip() for t in spec.split(",") if t.strip()]:
        tok = tok.split(":")[0].upper()
        if tok in idx:
            chosen.append(idx[tok])
        else:
            missing.append(tok)
    return chosen, missing


def split_by_role(chosen, role):
    """在显式列表里按 role 配对；role='sleeve'|'hand'。"""
    return [r for r in chosen if r.get("role") == role]
