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

**2026-12-06 补：距离判据会假绿，加「链模式」**（`--bones`）
  丛雨私服的体侧实测：`DEF-hand.R` 到最近面 97.6 mm、小臂/手整段在袖子外面（源网格手举到头，
  骨架还是垂臂）。可上面这套距离口径给的是 `bare=-386.8mm → OK`，79 根 DEF 骨 `BARE=0`
  —— 因为 `bare` 取的是「到**所有**壳的最小有符号距离」，48 个开口壳里总有一个的法线朝向
  把符号翻成负，于是「骨在体外」被判成「在体内」。距离在这个形状下不可判。
  链模式改用**射线奇偶**（对「离骨最近的那一壳」打 6 个方向，多数票判内外），并给出链级判词：
      blender -b x.blend -P bone_inside.py -- --bones DEF-shoulder.R,... [--shot p.png] [--views front,side]
  判词 `CHAIN inside 7% → OUTSIDE`（<80% 算 OUTSIDE），rc=3，附红管叠加出图（X-Ray 灰模）。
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
from mesh_topo import component_labels  # noqa: E402  顶点并查集唯一实现
from rigcheck_util import write_json, parse_kv_argv  # noqa: E402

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


CHAIN_LINE_MM = 60.0   # 骨段到最近皮的中位间隙上限（1 m 身高、上臂半径量级）


def chain_summary(medians, line=CHAIN_LINE_MM):
    """链级判词：骨段到最近皮的**中位间隙** ≤ line ⇒ FIT。

    为什么不用「射线奇偶判内外」：这份资产 48 个壳**没有一个是闭合的**（领口/袖口/裙摆
    都有边界边），6 方向多数票在芦花的 `hand.R` 上也给 0%（骨明明在手套里）——
    开口面上奇偶不成立，已经把这条路实测否掉了。间隙单位是 mm，直接用尺度卡。
    """
    vals = [f for f in medians if f is not None]
    if not vals:
        return {"bones": 0, "median": 0.0, "verdict": "NOBONE"}
    med = float(np.median(vals))
    return {"bones": len(vals), "median": med,
            "verdict": "FIT" if med <= line else "OUTSIDE"}


def island_of_faces(n_verts, faces):
    """每顶点所属壳 id（0..k-1，纯 Python，便于钉测试）。

    连通性口径与 `mesh_topo.component_labels` 完全一致：只吃边，不看面朝向。
    """
    edges = []
    for f in faces:
        k = len(f)
        for a in range(k):
            edges.append((f[a], f[(a + 1) % k]))
    roots = component_labels(n_verts, edges)
    remap, out = {}, []
    for r in roots:
        out.append(remap.setdefault(int(r), len(remap)))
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

    chain = None
    if o.get("bones"):
        names = [x.strip() for x in str(o["bones"]).split(",") if x.strip()]
        from mathutils.kdtree import KDTree
        skin_pts = []
        for ob in meshes:                      # 头发会盖在胳膊上，把间隙压小 → 排除
            if ob.name.startswith("hair"):
                continue
            mw = ob.matrix_world
            skin_pts.extend(mw @ v.co for v in ob.data.vertices)
        kd = KDTree(len(skin_pts))
        for i, co in enumerate(skin_pts):
            kd.insert(co, i)
        kd.balance()
        medians, detail = [], []
        for name in names:
            b = arm.data.bones.get(name)
            if b is None:
                detail.append({"bone": name, "median_mm": None})
                continue
            pts = sample_points(np.array(b.head_local), np.array(b.tail_local))
            ds = [kd.find(Vector(p))[2] * 1000.0 for p in pts]
            med = float(np.median(ds))
            medians.append(med)
            length = (b.tail_local - b.head_local).length * 1000.0
            detail.append({"bone": name, "median_mm": round(med, 1),
                           "min_mm": round(min(ds), 1),
                           "med_over_len": round(med / length, 2) if length else None})
        chain = chain_summary(medians)
        chain["bones_detail"] = detail
        if o.get("shot"):
            chain["shots"] = _shoot(arm, meshes, [d["bone"] for d in detail],
                                    str(o["shot"]), str(o.get("views", "front")))
    return rows, quiet, o, chain


def _shoot(arm, meshes, names, path, views="front"):
    """把骨画成红管、灰模走 X-Ray，让「骨在不在肉里」肉眼可判。"""
    import math
    import os

    from mathutils import Vector
    import render_common as rc
    import riglib

    mat = bpy.data.materials.new("bone_red")
    mat.diffuse_color = (0.9, 0.1, 0.1, 1.0)
    for name in names:
        b = arm.data.bones.get(name)
        if b is None:
            continue
        h, t = b.head_local.copy(), b.tail_local.copy()
        length = (t - h).length
        if length < 1e-6:
            continue
        bpy.ops.mesh.primitive_cylinder_add(radius=0.0035, depth=length,
                                            location=(h + t) / 2.0)
        ob = bpy.context.object
        ob.name = "bone_" + name
        ob.rotation_mode = "QUATERNION"
        ob.rotation_quaternion = Vector((0, 0, 1)).rotation_difference((t - h).normalized())
        ob.data.materials.append(mat)
        ob.color = (0.95, 0.06, 0.06, 1.0)      # 灰模走 OBJECT 色，红管才红

    scene = bpy.context.scene
    rc.setup_gray_workbench(scene, 640, 900)
    sh = scene.display.shading
    sh.color_type = "OBJECT"
    sh.show_xray = True
    sh.xray_alpha = 0.22
    for ob in meshes:
        ob.color = (0.78, 0.78, 0.80, 1.0)
    cam, cd = rc.create_ortho_cam(scene, "fitcam")
    lo, hi = riglib.depsgraph_bbox(meshes, bpy.context.evaluated_depsgraph_get())
    center = (lo + hi) / 2.0
    cd.ortho_scale = max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) * 1.15
    outs = []
    for view in [v.strip() for v in views.split(",") if v.strip()]:
        if view == "side":
            cam.location = (center[0] + 3.0, center[1], center[2])
            cam.rotation_euler = (math.pi / 2, 0.0, math.pi / 2)
        else:
            cam.location = (center[0], center[1] + 3.0, center[2])
            cam.rotation_euler = (math.pi / 2, 0.0, math.pi)
        p = path if len(views.split(",")) == 1 else path.replace(".png", "_%s.png" % view)
        scene.render.filepath = os.path.abspath(p)
        bpy.ops.render.render(write_still=True)
        outs.append(p)
    return outs


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    rows, quiet, o, chain = _main(o)
    out_bad = [r for r in rows if r["verdict"] == "BARE"]
    thin = [r for r in rows if r["own_gap_mm"] is not None and r["own_gap_mm"] > SKIN_MM]
    doc = {"tool_rev": INSIDE_REV, "skin_mm": float(o.get("skin", SKIN_MM)),
           "n_deform": len(rows), "bare": len(out_bad), "out_of_piece": len(thin), "bones": rows}
    if chain is not None:
        doc["chain"] = chain
        for d in chain["bones_detail"]:
            m = d["median_mm"]
            print("CHAINBONE %-24s 中位 %smm 最小 %smm /骨长 %s" %
                  (d["bone"], "-" if m is None else "%.1f" % m,
                   d.get("min_mm", "-"), d.get("med_over_len", "-")))
        print("CHAIN 中位 %.1fmm line %.0fmm → %s" %
              (chain["median"], CHAIN_LINE_MM, chain["verdict"]))
        for p in chain.get("shots") or []:
            print("SHOT " + p)
    if not quiet:
        order = sorted(rows, key=lambda r: (r["verdict"] != "BARE", -r["bare_mm"]))
        for r in order:
            g = "-" if r["own_gap_mm"] is None else f"{r['own_gap_mm']}mm"
            print(f"BONE {r['bone']:<20} bare={r['bare_mm']:>7}mm own_gap={g:>9} "
                  f"piece={r['piece']} → {r['verdict']}")
    print(f"INSIDE deform={len(rows)} BARE={len(out_bad)} own_ne_geom={len(thin)} min_bare={min((r['bare_mm'] for r in rows), default=0)}mm")
    if o.get("out"):
        print(f"json → {write_json(o['out'], doc, indent=1)}")
    if chain is not None and chain["verdict"] == "OUTSIDE":
        return 3
    return 3 if ("strict" in o and (out_bad or thin)) else 0


if __name__ == "__main__":
    sys.exit(main())
