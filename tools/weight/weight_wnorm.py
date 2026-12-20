"""weight_wnorm.py — 权重防弹衣：写入后强制归一 + 4 骨上限 + 落盘前自检。

判据（第 39 块）：任何权重注入/平滑脚本，落盘前顶点权重和 max 须 <= 1.05，否则读数作废。
>4 骨时按 glTF 约定先砍最小影响项，再归一一次（与引擎侧 4 骨上限一致）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导：仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import bpy


def _sums(ob):
    out = []
    for v in ob.data.vertices:
        out.append((v.index, sum(g.weight for g in v.groups)))
    return out


def check(ob, tol=1.05):
    s = _sums(ob)
    mx = max((x[1] for x in s), default=0.0)
    mn = min((x[1] for x in s), default=0.0)
    bad = [i for i, w in s if w > tol]
    return {"verts": len(s), "max": round(mx, 4), "min": round(mn, 4), "over_tol": len(bad), "tol": tol}


def normalize(ob, limit=4, eps=1e-5):
    """每个顶点：保留最大的 limit 个影响 → 按和归一。"""
    n_trim = 0
    for v in ob.data.vertices:
        gs = [(g.group, g.weight) for g in v.groups if g.weight > eps]
        if len(gs) > limit:
            gs.sort(key=lambda t: -t[1])
            for gi, _w in gs[limit:]:
                ob.vertex_groups[gi].remove([v.index])
                n_trim += 1
            gs = gs[:limit]
        tot = sum(w for _g, w in gs)
        if tot <= 1e-9:
            continue
        for gi, w in gs:
            ob.vertex_groups[gi].add([v.index], w / tot, 'REPLACE')
    return {"trimmed": n_trim}


def enforce(ob, tol=1.05, limit=4, tag=""):
    r = normalize(ob, limit=limit)
    c = check(ob, tol)
    print("WNORM %s %s" % (tag, c))
    if c["over_tol"]:
        raise SystemExit("WNORM_FAIL 顶点权重和超 %.2f 的顶点 %d 个" % (tol, c["over_tol"]))
    return c
