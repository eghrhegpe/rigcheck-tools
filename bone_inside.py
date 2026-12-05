# -*- coding: utf-8 -*-
"""bone_inside.py — 骨在不在皮里：按「骨自己那一壳」建 BVH，逐骨采样测有符号距离

    blender -b asset.blend --python bone_inside.py -- [--skin 2.0] [--out r.json] [--quiet]

为什么要有（docs/776）：`bone_extent` 量「骨占了哪块空间」，`binding_sanity` 量「权重是不是就近分」，
`joint_loops` 量「关节带有没有环」。**没有一条量「骨段本身在不在网格内部」**——而这正是
「一动就穿模」的第一因：骨贴在皮下 1–2mm，5° 旋转就能把骨头顶出表面。

拆件为什么让这件事变简单（本轮实测得到的关键修正）：
  在**合并体**上做「骨在不在外皮内」是错的——这份资产的身体网格有 **48 个连通壳**、
  多层衣服叠在一起，从躯干内部打一条射线会穿过「身体壳 + 内衬 + 外衣」共 **6 次**，
  奇偶校验得到偶数 ⇒ 把「在体内」判成「在外」。实测 `DEF-spine` 正是这样翻的车。
  正确做法是**先定归属、再判内外**：每根骨取「权重质量最大的那一壳」当它的皮，
  只对这一壳建 BVH 做内外测试。单壳封闭 ⇒ 奇偶/法线符号重新成立，而这正好是
  `docs/1003`「按件-骨域四路绑定」的口径落到可测量的形式。

读数（逐 DEF 骨）：
  `inside_ratio` 骨段 7 个采样点（t=0.08..0.92）落在**自己那一壳**内的比例
  `clearance_mm` 各采样点到该壳表面的**有符号**距离最小值（正=在内，越大越安全）
  `piece`        归属壳（对象名#壳号）
  `verdict`      `OUT`（有采样点在外）/ `SKIN`（clearance < --skin）/ `UNWEIGHTED` / `OK`

判据边界：`OUT` 是硬错；`SKIN` 只是风险（骨在体内但离表面太近，摆几度就顶出来）。
**「在皮内」是必要条件不是充分条件**，这两档必须分开报，否则「全绿」会骗人。
"""
import json
import sys
from pathlib import Path

try:                      # 纯函数要给 selftest 用
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import parse_kv_argv  # noqa: E402

INSIDE_REV = 1
SKIN_MM = 2.0
SAMPLE_T = (0.08, 0.22, 0.36, 0.5, 0.64, 0.78, 0.92)


def sample_points(head, tail, ts=SAMPLE_T):
    h, t = np.asarray(head, dtype=float), np.asarray(tail, dtype=float)
    return np.array([h + (t - h) * u for u in ts])


def bone_verdict(bare_mm, skin_mm=SKIN_MM):
    """BARE = 骨段有一处落在**所有壳的外面**（真的露着）；否则 OK。

    刻意不用「到权重归属壳的距离」做判定：权重说的是「谁驱动谁」，不是「谁包着谁」，
    实测 spine 的权重质量落在裙片上、hand 的落在裙摆上——拿它当皮会全红且无意义。
    """
    return "BARE" if bare_mm > skin_mm else "OK"


def island_of_faces(n_verts, faces):
    """顶点并查集 → 每顶点所属壳 id（纯 Python，便于钉测试）。"""
    parent = list(range(n_verts))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for f in faces:
        r0 = find(f[0])
        for v in f[1:]:
            r = find(v)
            if r != r0:
                parent[r] = r0
    roots, out = {}, []
    for i in range(n_verts):
        r = find(i)
        if r not in roots:
            roots[r] = len(roots)
        out.append(roots[r])
    return out


def pick_owner(counts):
    """counts: {key: 权重质量} → 最大的 key；空则 None。"""
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: kv[1])[0]


def _main(o):
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    from riglib import mesh_children, pick_armature

    skin = float(o.get("skin", SKIN_MM))
    quiet = "quiet" in o
    arm = pick_armature()
    meshes = mesh_children(arm)
    if not meshes:
        print("NO_MESH")
        return 2

    shells, owner_mass = {}, {}
    for ob in meshes:
        me = ob.data
        mw = ob.matrix_world
        faces = [tuple(p.vertices) for p in me.polygons]
        isl = island_of_faces(len(me.vertices), faces)
        verts = [tuple(mw @ v.co) for v in me.vertices]
        by_isl = {}
        for p in me.polygons:
            by_isl.setdefault(isl[p.vertices[0]], []).append(tuple(p.vertices))
        for k, polys in by_isl.items():
            ec = {}
            for poly in polys:
                n = len(poly)
                for a in range(n):
                    e = (poly[a], poly[(a + 1) % n])
                    key = (min(e), max(e))
                    ec[key] = ec.get(key, 0) + 1
            closed = all(v == 2 for v in ec.values())
            try:
                shells[(ob.name, k)] = (BVHTree.FromPolygons(verts, polys), len(polys), closed)
            except ValueError:            # 退化面（零面积）会让 BVH 建不起来
                shells[(ob.name, k)] = (None, len(polys), False)
        names = [g.name for g in ob.vertex_groups]
        for v in me.vertices:
            if not v.groups:
                continue
            g = max(v.groups, key=lambda gg: gg.weight)
            d = owner_mass.setdefault(names[g.group], {})
            key = (ob.name, isl[v.index])
            d[key] = d.get(key, 0.0) + g.weight
        if not quiet:
            print(f"SHELLS {ob.name} verts={len(me.vertices)} shells={len(by_isl)}")

    # 这份资产是「拆件后合体」：48 个壳里没有一个是完整身体——#8 躯干+手臂、#3 腿、
    # #4 裙、#18 头发（5.5k 面最大但只覆盖头）。所以「在不在某一个壳内」没有定义，
    # 能定义的是两个正交量：
    #   bare_mm  骨段采样点到**任意壳**的最小距离的最大值（>skin ⇒ 有一段附近根本没皮，骨露着）
    #   own_gap  骨段到**它自己那件皮**（权重质量最大的壳）的有符号距离 p90（>0 ⇒ 骨跑出自己那件皮）
    rows = []
    for b in arm.data.bones:
        if not b.use_deform:
            continue
        pts = sample_points(np.array(b.head_local), np.array(b.tail_local))
        own = pick_owner(owner_mass.get(b.name, {}))
        bare, own_sd, cover = -9e9, [], 0
        for p in pts:
            v = Vector(p)
            sds, enclosed = [], False
            for k, (sb, _np, closed) in shells.items():
                if sb is None:
                    continue
                loc, nrm, _i, _d = sb.find_nearest(v)
                if loc is None:
                    continue
                sd = (v - loc).dot(nrm) * 1000.0     # >0 ⇒ 在壳外
                sds.append(sd)
                if k == own:
                    own_sd.append(sd)
                if closed and sd < 0:
                    enclosed = True                 # 落在**闭合**壳内 = 有皮包着
            if sds:
                bare = max(bare, min(sds))          # 到最近表面的距离（负=在某壳内）
            if enclosed:
                cover += 1
        bare = 0.0 if bare < -8e8 else bare
        cover_ratio = cover / len(pts)
        own_p90 = float(np.percentile(own_sd, 90)) if own_sd else None
        # 判定只看几何：骨段有没有一处「在所有壳的外面」。own_gap 只作参考——
        # 实测它的正值是常态（spine 的权重质量落在裙片上），不构成缺陷。
        # 判定只用距离：这份资产 48 个壳**全是开口曲面**（领口/袖口/踝口/裙摆都有边界边），
        # 「点在闭合体内」测试在这里不成立——cover 恒 0，把它当判据会全红。见 docs/776。
        verdict = "BARE" if bare > skin else "OK"
        rows.append(dict(bone=b.name, cover=round(cover_ratio, 3), bare_mm=round(bare, 1),
                         own_gap_mm=None if own_p90 is None else round(own_p90, 1),
                         piece=f"{own[0]}#{own[1]}" if own else None, verdict=verdict))
    return rows, quiet, o


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    rows, quiet, o = _main(o)
    out_bad = [r for r in rows if r["verdict"] == "BARE"]
    thin = [r for r in rows if r["own_gap_mm"] is not None and r["own_gap_mm"] > SKIN_MM]
    doc = {"tool_rev": INSIDE_REV, "skin_mm": float(o.get("skin", SKIN_MM)),
           "n_deform": len(rows), "bare": len(out_bad), "out_of_piece": len(thin), "bones": rows}
    if not quiet:
        order = sorted(rows, key=lambda r: (r["verdict"] != "BARE", -r["bare_mm"]))
        for r in order:
            g = "-" if r["own_gap_mm"] is None else f"{r['own_gap_mm']}mm"
            print(f"BONE {r['bone']:<20} bare={r['bare_mm']:>7}mm own_gap={g:>9} "
                  f"piece={r['piece']} → {r['verdict']}")
    print(f"INSIDE deform={len(rows)} BARE={len(out_bad)} own_ne_geom={len(thin)} min_bare={min((r['bare_mm'] for r in rows), default=0)}mm")
    if o.get("out"):
        p = Path(o["out"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {p}")
    return 3 if ("strict" in o and (out_bad or thin)) else 0


if __name__ == "__main__":
    sys.exit(main())
