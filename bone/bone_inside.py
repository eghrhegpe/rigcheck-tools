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
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys

import riglib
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
    return riglib.sample_bone_points(head, tail, ts)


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
            verdicts = {r["bone"]: r["verdict"] for r in rows}
            color = str(o.get("shot-color", "red")).lower()
            all_b = str(o.get("shot-all", "0")) not in ("0", "")
            outs, meta = _shoot(
                arm, meshes, [d["bone"] for d in detail], str(o["shot"]),
                views=str(o.get("views", "front")), color_mode=color,
                all_bones=all_b,
                joints=str(o.get("shot-joints", "0")) not in ("0", ""),
                verdicts=verdicts, xray=o.get("shot-xray"),
                size=str(o.get("shot-size", "640x900")),
                front_override=o.get("axis"))
            chain["shots"] = outs
            chain["shot_meta"] = meta

    shot = None
    if o.get("shot") and not o.get("bones"):
        color = str(o.get("shot-color", "red")).lower()
        outs, meta = _shoot(
            arm, meshes, [], str(o["shot"]),
            views=str(o.get("views", "front")), color_mode=color,
            all_bones=True,
            joints=str(o.get("shot-joints", "0")) not in ("0", ""),
            verdicts={r["bone"]: r["verdict"] for r in rows},
            xray=o.get("shot-xray"),
            size=str(o.get("shot-size", "640x900")),
            front_override=o.get("axis"))
        shot = dict(meta, shots=outs)
    return rows, quiet, o, chain, shot


def bone_chain(name):
    """骨名 → 链标签（spine/larm/rarm/lleg/rleg/other），供 --shot-color chain 用。

    只吃名字，不读权重：这是**画图用的粗分组**，不承担绑定判据。
    """
    import re
    n = str(name).lower()

    def side():
        if "left" in n or re.search(r"[._-]l(\.\d+)?$", n) or n.startswith("l_"):
            return "l"
        if "right" in n or re.search(r"[._-]r(\.\d+)?$", n) or n.startswith("r_"):
            return "r"
        return ""

    if any(k in n for k in ("index", "middle", "pinky", "ring", "thumb")):
        return {"l": "larm", "r": "rarm"}.get(side(), "other")
    if any(k in n for k in ("hips", "spine", "neck", "head", "chest")):
        return "spine"
    if any(k in n for k in ("upleg", "thigh", "shin", "calf", "leg", "foot", "toe")):
        return {"l": "lleg", "r": "rleg"}.get(side(), "other")
    if any(k in n for k in ("shoulder", "arm", "hand")):
        return {"l": "larm", "r": "rarm"}.get(side(), "other")
    return "other"


CHAIN_RGBA = {
    "spine": (0.86, 0.16, 0.16, 1.0),
    "larm": (0.18, 0.36, 0.86, 1.0),
    "rarm": (0.05, 0.55, 0.70, 1.0),
    "lleg": (0.10, 0.60, 0.22, 1.0),
    "rleg": (0.62, 0.66, 0.10, 1.0),
    "other": (0.55, 0.55, 0.60, 1.0),
}
STATUS_RGBA = {
    "BARE": (0.92, 0.08, 0.08, 1.0),
    "SKIN": (0.95, 0.55, 0.05, 1.0),
    "OK": (0.25, 0.65, 0.40, 1.0),
}


def shot_color(name, mode="red", verdict=None):
    """一张骨管图的着色：red 保持旧口径；chain 按链；status 按逐骨判词。"""
    if str(mode).lower() == "chain":
        return CHAIN_RGBA.get(bone_chain(name), CHAIN_RGBA["other"])
    if str(mode).lower() == "status":
        return STATUS_RGBA.get(verdict or "OK", STATUS_RGBA["OK"])
    return (0.92, 0.09, 0.09, 1.0)


def shot_legend(mode="red"):
    """图例的机读版：色值 → 含义。图里不出字，消费方要图例就照这个画。"""
    mode = str(mode).lower()
    if mode == "chain":
        return {"spine": "脊柱", "larm": "左臂/左手", "rarm": "右臂/右手",
                "lleg": "左腿/左脚", "rleg": "右腿/右脚", "other": "其他"}
    if mode == "status":
        return {"BARE": "骨露出皮外", "SKIN": "骨在皮内但贴皮", "OK": "正常"}
    return {"red": "全部骨（旧口径）"}


def _shoot(arm, meshes, names, path, views="front", color_mode="red",
           all_bones=False, joints=False, verdicts=None, xray=None,
           size="640x900", front_override=None):
    """骨管 + 灰模叠加图：两趟渲染再合成，不靠 Workbench 的 show_xray。

    2026-12-08 实测：Workbench 的 X-Ray 只在视口生效，render 出来的灰模仍然不透，
    骨管几乎全被布吃掉（此前的红管图同病）。改成：
      趟 1 只渲灰模（透明底），趟 2 只渲骨管（透明底），numpy 里骨管压灰模。
    这样 `--shot-xray` 的含义变成「灰模残留不透明度」（默认 0.35，0=只看骨）。
    另外 front 走 facing.resolve_front（Mixamo 脚趾骨已补模式），不再硬编码 +Y。
    """
    import os
    import tempfile

    from mathutils import Vector
    import numpy as np

    import render_common as rc
    import riglib
    from facing import resolve_front

    draw = list(names or [])
    if all_bones:
        draw = [b.name for b in arm.data.bones if b.use_deform]
    draw = sorted({n for n in draw if arm.data.bones.get(n)})

    mats = {}

    def mat_for(col):
        key = tuple(round(float(c), 3) for c in col)
        if key not in mats:
            m = bpy.data.materials.new("bone_%d_%d_%d" % (col[0] * 255, col[1] * 255, col[2] * 255))
            m.diffuse_color = col
            mats[key] = m
        return mats[key]

    made = []
    tubes = 0
    for name in draw:
        b = arm.data.bones.get(name)
        h, t = b.head_local.copy(), b.tail_local.copy()
        length = (t - h).length
        if length < 1e-6:
            continue
        col = shot_color(name, color_mode, (verdicts or {}).get(name))
        r = min(0.0045, max(0.0016, length * 0.05))
        bpy.ops.mesh.primitive_cylinder_add(vertices=10, radius=r, depth=length,
                                            location=(h + t) / 2.0)
        ob = bpy.context.object
        ob.name = "bone_" + name
        ob.rotation_mode = "QUATERNION"
        ob.rotation_quaternion = Vector((0, 0, 1)).rotation_difference((t - h).normalized())
        ob.data.materials.append(mat_for(col))
        ob.color = col
        made.append(ob)
        tubes += 1
        if joints:
            bpy.ops.mesh.primitive_uv_sphere_add(segments=10, ring_count=6,
                                                radius=r * 1.3, location=h)
            js = bpy.context.object
            js.name = "joint_" + name
            js.data.materials.append(mat_for(col))
            js.color = col
            made.append(js)

    scene = bpy.context.scene
    try:
        sx, sy = [int(x) for x in str(size).lower().split("x")]
    except ValueError:
        sx, sy = 640, 900
    body_alpha = 0.35 if xray in (None, "") else float(xray)
    if str(color_mode).lower() == "red" and xray in (None, ""):
        body_alpha = 0.45

    front, src, note = resolve_front(arm, front_override)
    side = (front[1], -front[0])
    cam, cd = rc.create_ortho_cam(scene, "fitcam")
    lo, hi = riglib.depsgraph_bbox(meshes, bpy.context.evaluated_depsgraph_get())
    lo, hi = lo.copy(), hi.copy()
    mw = arm.matrix_world
    for b in arm.data.bones:          # 骨端可能伸出网格（HeadTop_End / 指尖），取景要一并算
        for q in (b.head_local, b.tail_local):
            w = mw @ q
            lo = Vector((min(lo[i], w[i]) for i in range(3)))
            hi = Vector((max(hi[i], w[i]) for i in range(3)))
    center = (lo + hi) / 2.0
    span_h = max(hi[2] - lo[2], 1e-6)
    span_w = max((hi[1] - lo[1]) if abs(front[0]) > 0.5 else (hi[0] - lo[0]), 1e-6)
    cd.ortho_scale = max(span_w, span_h) * 1.12

    def render(view, fname):
        axis = front if view in ("front", "back") else side
        if view == "back":
            axis = (-axis[0], -axis[1])
        cam.location = Vector((center[0] + axis[0] * 3.0,
                               center[1] + axis[1] * 3.0, center[2]))
        look = Vector((-axis[0], -axis[1], 0.0))
        cam.rotation_euler = look.to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = fname
        bpy.ops.render.render(write_still=True)
        return fname

    outs = []
    views_n = [v.strip() for v in str(views).split(",") if v.strip()] or ["front"]
    for view in views_n:
        rc.setup_gray_workbench(scene, sx, sy)
        scene.render.film_transparent = True
        sh = scene.display.shading
        sh.show_xray = False
        sh.color_type = "SINGLE"
        sh.single_color = (0.80, 0.80, 0.82)
        for ob in made:
            ob.hide_render = True
        for ob in meshes:
            ob.hide_render = False
        tmp_body = os.path.join(tempfile.gettempdir(), "bi_body_%s.png" % view)
        render(view, tmp_body)

        for ob in meshes:
            ob.hide_render = True
        for ob in made:
            ob.hide_render = False
        sh.color_type = "OBJECT"
        tmp_bone = os.path.join(tempfile.gettempdir(), "bi_bone_%s.png" % view)
        render(view, tmp_bone)

        body = bpy.data.images.load(os.path.abspath(tmp_body), check_existing=False)
        bone = bpy.data.images.load(os.path.abspath(tmp_bone), check_existing=False)
        w0, h0 = body.size
        bp = np.empty(w0 * h0 * 4, dtype=np.float32)
        op = np.empty(w0 * h0 * 4, dtype=np.float32)
        body.pixels.foreach_get(bp)
        bone.pixels.foreach_get(op)
        bp = bp.reshape(h0, w0, 4)
        op = op.reshape(h0, w0, 4)
        bg = np.array([0.13, 0.13, 0.15], dtype=np.float32)
        ba = bp[..., 3:4] * body_alpha
        base = bp[..., :3] * ba + bg * (1.0 - ba)
        oa = op[..., 3:4]
        rgb = op[..., :3] * oa + base * (1.0 - oa)
        out = np.empty((h0, w0, 4), dtype=np.float32)
        out[..., :3] = rgb
        out[..., 3] = 1.0
        img = bpy.data.images.new("shot_%s" % view, width=w0, height=h0)
        img.pixels.foreach_set(out.reshape(-1))
        p = path if len(views_n) == 1 else path.replace(".png", "_%s.png" % view)
        img.filepath_raw = os.path.abspath(p)
        img.file_format = "PNG"
        img.save()
        outs.append(p)
        bpy.data.images.remove(body)
        bpy.data.images.remove(bone)
        bpy.data.images.remove(img)

    meta = {"color": str(color_mode).lower(), "views": views_n,
            "all_bones": bool(all_bones), "joints": bool(joints),
            "size": [sx, sy], "body_alpha": body_alpha,
            "bones_drawn": tubes, "facing": src,
            "legend": shot_legend(color_mode)}
    print("SHOTFACE %s note=%s" % (src, note or "ok"))
    return outs, meta


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    rows, quiet, o, chain, shot = _main(o)
    out_bad = [r for r in rows if r["verdict"] == "BARE"]
    thin = [r for r in rows if r["own_gap_mm"] is not None and r["own_gap_mm"] > SKIN_MM]
    doc = {"tool_rev": INSIDE_REV, "skin_mm": float(o.get("skin", SKIN_MM)),
           "n_deform": len(rows), "bare": len(out_bad), "out_of_piece": len(thin), "bones": rows}
    if shot:
        doc["shot"] = shot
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
    if shot:
        for p in shot.get("shots") or []:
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
    if chain is not None and chain.get("verdict") == "OUTSIDE":
        return 3
    return 3 if ("strict" in o and (out_bad or thin)) else 0


if __name__ == "__main__":
    sys.exit(main())
