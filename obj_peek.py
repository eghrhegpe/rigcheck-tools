"""obj_peek.py — 不开 Blender 读 OBJ：面数/四边形占比/连通块/边界边/UV/材质

    python _rigcheck\\obj_peek.py x.obj [y.obj ...] [--json out.json]

为什么单写一个：智能网格（quad remesh）的卖点是「四边形 + 面数可控」，这两条决定了
能不能进预算闸门。Blender 导入一次要十几秒，这里纯 Python 读文本，一个文件 2–3 秒。

读得懂的就这些字段，读不懂的不猜：v/vt/vn/f、面片边数直方图、包围盒、连通块数、
边界边（只用一次）与非流形边（用超过两次）、是否有 UV、引用的 mtllib。
"""
import json
import os
import sys
from collections import defaultdict


def peek(path):
    nv = nvt = nvn = 0
    arity = defaultdict(int)
    xs, ys, zs = [], [], []
    faces = []
    mtllib = None
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                nv += 1
                p = line.split()
                xs.append(float(p[1]))
                ys.append(float(p[2]))
                zs.append(float(p[3]))
            elif line.startswith("vt "):
                nvt += 1
            elif line.startswith("vn "):
                nvn += 1
            elif line.startswith("f "):
                idx = [int(t.split("/")[0]) for t in line.split()[1:]]
                arity[len(idx)] += 1
                faces.append(idx)
            elif line.startswith("mtllib"):
                mtllib = line.split(None, 1)[1].strip() if " " in line else ""

    # 拓扑：边使用次数、连通块（按共享顶点合并）
    parent = list(range(nv + 1))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    edge_use = defaultdict(int)
    for idx in faces:
        base = idx[0]
        for k in range(len(idx)):
            a, b = idx[k], idx[(k + 1) % len(idx)]
            edge_use[(a, b) if a < b else (b, a)] += 1
            union(base, b)

    used = {v for idx in faces for v in idx}
    comps = defaultdict(int)
    for v in used:
        comps[find(v)] += 1
    sizes = sorted(comps.values(), reverse=True)

    # 近似重合顶点：按 0.1 mm 网格量化后统计重复，用来估「焊一下能闭合多少」
    grid = defaultdict(int)
    for x, y, z in zip(xs, ys, zs):
        grid[(round(x, 4), round(y, 4), round(z, 4))] += 1
    dup = sum(c - 1 for c in grid.values() if c > 1)

    boundary = sum(1 for c in edge_use.values() if c == 1)
    nonmanifold = sum(1 for c in edge_use.values() if c > 2)
    tri_equiv = arity.get(3, 0) + 2 * arity.get(4, 0) + sum((k - 2) * n for k, n in arity.items() if k > 4)

    # 焊接模拟：把 0.1 mm 内重合的顶点合并，重算连通块与边界边。
    # 这一步回答「智能网格留下的碎块，焊一下能回到几个连通块」——决定能不能绑。
    qmap, remap = {}, {}
    for i, (x, y, z) in enumerate(zip(xs, ys, zs), 1):
        key = (round(x, 4), round(y, 4), round(z, 4))
        if key in qmap:
            remap[i] = qmap[key]
        else:
            qmap[key] = i
            remap[i] = i
    wf = [[remap[v] for v in idx] for idx in faces]
    wparent = list(range(nv + 1))

    def wfind(a):
        while wparent[a] != a:
            wparent[a] = wparent[wparent[a]]
            a = wparent[a]
        return a

    wedge = defaultdict(int)
    for idx in wf:
        base = idx[0]
        for k in range(len(idx)):
            a, b = idx[k], idx[(k + 1) % len(idx)]
            wedge[(a, b) if a < b else (b, a)] += 1
            ra, rb = wfind(base), wfind(b)
            if ra != rb:
                wparent[rb] = ra
    wcomps = defaultdict(int)
    for v in {v for idx in wf for v in idx}:
        wcomps[wfind(v)] += 1

    # 法线一致性：绕向相反的两面共用一条边时，(a,b) 的遍历方向必须相反。
    # 同向 = 至少一张面朝反了（引擎里表现为黑面/翻面）。
    edge_dir = defaultdict(list)
    for fi, idx in enumerate(wf):
        for k in range(len(idx)):
            a, b = idx[k], idx[(k + 1) % len(idx)]
            edge_dir[(a, b) if a < b else (b, a)].append(1 if a < b else -1)
    flip_edges = sum(1 for d in edge_dir.values() if len(d) == 2 and d[0] == d[1])

    # 每块的有向体积：负 = 整块翻面（只对接近闭合的块可靠，开壳会偏）。
    vol = defaultdict(float)
    coords = list(zip(xs, ys, zs))
    for idx in wf:
        p = [coords[i - 1] for i in idx]
        for k in range(1, len(p) - 1):
            a, b, c = p[0], p[k], p[k + 1]
            vol[wfind(idx[0])] += (
                a[0] * (b[1] * c[2] - b[2] * c[1])
                - a[1] * (b[0] * c[2] - b[2] * c[0])
                + a[2] * (b[0] * c[1] - b[1] * c[0])
            ) / 6.0
    neg_vol_comps = sum(1 for v in vol.values() if v < 0)
    # 近似零体积 = 单层薄片（裙片、发片、睫毛这类没有厚度的面），绑骨摆动时会露出背面
    sheet_comps = sum(1 for v in vol.values() if abs(v) < 1e-8)

    return {
        "file": os.path.abspath(path),
        "mb": round(os.path.getsize(path) / 1048576, 2),
        "verts": nv, "uv": nvt, "normals": nvn,
        "faces": sum(arity.values()),
        "arity": {str(k): v for k, v in sorted(arity.items())},
        "quads_pct": round(100.0 * arity.get(4, 0) / max(1, sum(arity.values())), 1),
        "tri_equiv": tri_equiv,
        "bbox_m": [round(min(xs), 3), round(max(xs), 3),
                   round(min(ys), 3), round(max(ys), 3),
                   round(min(zs), 3), round(max(zs), 3)] if xs else None,
        # OBJ 的上轴不规范：这里只报三轴跨度，别把它当身高用
        "size_m": [round(max(xs) - min(xs), 3), round(max(ys) - min(ys), 3),
                   round(max(zs) - min(zs), 3)] if xs else None,
        "height_m": round(max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs)), 3) if xs else None,
        "flip_edges": flip_edges,
        "neg_vol_comps": neg_vol_comps,
        "sheet_comps": sheet_comps,
        "components": len(comps),
        "comp_top": sizes[:8],
        "comp_lt_100": sum(1 for s in sizes if s < 100),
        "dup_verts": dup,
        "weld_verts": len(qmap),
        "weld_components": len(wcomps),
        "weld_largest_pct": round(100.0 * max(wcomps.values()) / max(1, sum(wcomps.values())), 1) if wcomps else 0.0,
        "weld_boundary_edges": sum(1 for c in wedge.values() if c == 1),
        "weld_nonmanifold_edges": sum(1 for c in wedge.values() if c > 2),
        "largest_comp_pct": round(100.0 * max(comps.values()) / max(1, len(used)), 1) if comps else 0.0,
        "boundary_edges": boundary,
        "nonmanifold_edges": nonmanifold,
        "mtllib": mtllib,
    }


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = None
    if "--json" in sys.argv:
        out = sys.argv[sys.argv.index("--json") + 1]
        args = [a for a in args if a != out]
    rows = []
    for p in args:
        r = peek(p)
        rows.append(r)
        a = r["arity"]
        print(f"{os.path.basename(p):34s} v={r['verts']:7d} f={r['faces']:7d} "
              f"tri={a.get('3', 0):6d} quad={a.get('4', 0):6d} ngon={sum(v for k, v in a.items() if int(k) > 4):4d} "
              f"quad%={r['quads_pct']:5.1f} tri≈{r['tri_equiv']:7d} size={r['size_m']}m "
              f"comp={r['components']:3d} bnd={r['boundary_edges']:5d} nm={r['nonmanifold_edges']:4d} "
              f"uv={r['uv']} mtl={'Y' if r['mtllib'] else '-'}")
        print(f"{'':34s}   最大块 {r['largest_comp_pct']}%，前几块 {r['comp_top'][:5]}，"
              f"<100 点的小块 {r['comp_lt_100']} 个，重合顶点 {r['dup_verts']}，"
              f"绕向冲突边 {r['flip_edges']}，体积为负的块 {r['neg_vol_comps']}，"
              f"零体积薄片块 {r['sheet_comps']}")
        print(f"{'':34s}   焊 0.1mm 后：顶点 {r['weld_verts']}，连通块 {r['weld_components']}"
              f"（最大块 {r['weld_largest_pct']}%），边界边 {r['weld_boundary_edges']}，"
              f"非流形边 {r['weld_nonmanifold_edges']}")

    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=1)
        print(f"json → {out}")
    return 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))   # -I 会把脚本目录一并摘掉
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
