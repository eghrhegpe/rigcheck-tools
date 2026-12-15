# -*- coding: utf-8 -*-
"""backface_probe.py — 用「可见性」独立判外露面的朝向（不碰邻域、不碰 Jacobian）

## 为什么还要一把尺

`orient_audit` 判绕向靠**邻面传播**，`quad_oriented` 判质量靠**角点参考**，两者都绕不开
「参考从哪来」。可见性不需要参考：从外面打一条射线，**第一个被打到的面就是外露面**，
它若背对射线，引擎开背面剔除时这块就没了。这是唯一一条只用几何 + 光线就能给出的
「绝对朝向」证据，正好补 ADR-017 要的独立性。

## 判据

对每个方向 d（球面均布），从 `c − d·R` 沿 d 打射线：

    hit 是这张面自己  →  该面在这个方向上是外露面（可被看见）
    且 dot(n, −d) < 0 →  正对观察者：渲染正常
    且 dot(n, −d) > 0 →  **外露却是背面**：开剔除就消失（本工具要数的就是它）

`culled_ratio = 外露却背面的方向数 / 外露方向数`。薄片两面都外露时，比值天然接近 0.5
（一侧总有一半方向是背面），所以读数**必须按面积加权、并与分类交叉看**，不能单独当缺陷率。

## 用法

    blender -b --factory-startup -P _rigcheck/backface_probe.py -- \
        --src x.obj --outdir D --tag v4 [--dirs 12] [--codes codes.json] [--render]

`--codes` 给 `orient_audit` 的 face_codes（V/I/J/U 字符串），用来分组统计。
`--render` 额外出「开/关背面剔除」两组四视图，供像素级对比。
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def _argv():
    a = sys.argv
    return a[a.index("--") + 1:] if "--" in a else []


def _kv(argv):
    out, i = {}, 0
    while i < len(argv):
        if argv[i].startswith("--"):
            k = argv[i][2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            else:
                v = "1"
            out[k.replace("-", "_")] = v
        i += 1
    return out


def load_obj(path):
    vs, fs = [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                vs.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                fs.append([int(t.split("/")[0]) - 1 for t in line.split()[1:]])
    return [Vector(v) for v in vs], fs


def sphere_dirs(n):
    """Fibonacci 球面均布方向（粗糙但各向同性，够用）。"""
    out = []
    ga = math.pi * (3.0 - math.sqrt(5.0))
    for i in range(n):
        y = 1.0 - (i + 0.5) * 2.0 / n
        r = math.sqrt(max(0.0, 1.0 - y * y))
        th = ga * i
        out.append(Vector((math.cos(th) * r, y, math.sin(th) * r)).normalized())
    return out


def newell(V, f):
    n = Vector((0.0, 0.0, 0.0))
    k = len(f)
    for i in range(k):
        n += V[f[i]].cross(V[f[(i + 1) % k]])
    return n


def face_area(V, f):
    P = [V[i] for i in f]
    s = 0.0
    for i in range(1, len(f) - 1):
        s += 0.5 * (P[i] - P[0]).cross(P[i + 1] - P[0]).length
    return s


def probe(src, outdir, tag, dirs=12, codes=None, render=False, zup=True):
    V, F = load_obj(src)
    if zup:                     # OBJ 是 Y-up（Tripo 导出未转轴）：转到 Z-up，身高才在 Z 上
        V = [Vector((v.x, -v.z, v.y)) for v in V]
    if not V or not F:
        print("backface_probe: 空网格")
        return 2
    lo = Vector((min(v.x for v in V), min(v.y for v in V), min(v.z for v in V)))
    hi = Vector((max(v.x for v in V), max(v.y for v in V), max(v.z for v in V)))
    R = 1.2 * (hi - lo).length

    tri = []
    tri_of = []
    for fi, f in enumerate(F):
        for i in range(1, len(f) - 1):
            tri.append((f[0], f[i], f[i + 1]))
            tri_of.append(fi)
    bvh = BVHTree.FromPolygons([tuple(v) for v in V], tri, all_triangles=True, epsilon=0.0)

    normals = [newell(V, f) for f in F]
    areas = [face_area(V, f) for f in F]
    cents = [sum((V[i] for i in f), Vector((0.0, 0.0, 0.0))) / float(len(f)) for f in F]

    DD = sphere_dirs(int(dirs))
    vis = [0] * len(F)
    cull = [0] * len(F)
    for fi in range(len(F)):
        n = normals[fi]
        if n.length < 1e-14:
            continue
        nn = n.normalized()
        c = cents[fi]
        for d in DD:
            loc, nor, idx, dist = bvh.ray_cast(c - d * R, d, R * 2.2)
            if idx is None or tri_of[idx] != fi:
                continue
            vis[fi] += 1
            if nn.dot(-d) <= 0.0:
                cull[fi] += 1

    def summarize(idx):
        a = sum(areas[i] for i in idx)
        cv = sum(areas[i] * (cull[i] / vis[i]) for i in idx if vis[i])
        seen = sum(1 for i in idx if vis[i])
        return {"faces": len(idx), "area_mm2": round(a * 1e6, 1),
                "seen_faces": seen,
                "visible_back_ratio_area": round(cv / a, 4) if a else None,
                "faces_never_seen": len(idx) - seen}

    groups = {"ALL": list(range(len(F)))}
    cs_list = None
    if codes:
        with open(codes, "r", encoding="utf-8") as f:
            cs = json.load(f)["codes"]
        cs_list = cs if len(cs) == len(F) else None
        if cs_list:
            for ch, name in (("V", "class_V"), ("I", "class_I"), ("J", "class_J"), ("U", "class_U")):
                groups[name] = [i for i, c in enumerate(cs) if c == ch]
        else:
            groups["_warn"] = []

    out = {"src": os.path.abspath(src), "tag": tag, "faces": len(F),
           "dirs": len(DD), "radius": round(R, 3),
           "groups": {k: summarize(v) for k, v in groups.items() if v or k == "ALL"}}
    worst = sorted([i for i in range(len(F)) if vis[i] >= 3],
                   key=lambda i: -(cull[i] / vis[i]))[:12]
    out["worst_faces"] = [{"face": i, "ratio": round(cull[i] / vis[i], 3),
                           "visible": vis[i], "area_mm2": round(areas[i] * 1e6, 2),
                           "code": (cs_list[i] if cs_list else None)} for i in worst]

    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "%s_backface.json" % tag)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)

    for k, v in out["groups"].items():
        print("BF %-8s %6d 面 %10.1f mm² 外露 %.1f%% 外露却背面(面积加权) %s"
              % (k, v["faces"], v["area_mm2"],
                 100.0 * v["seen_faces"] / max(v["faces"], 1), v["visible_back_ratio_area"]))
    print("BF → %s（%s 方向）" % (path, len(DD)))

    if render:
        _render(src, V, F, outdir, tag)
    return 0


def view_setup(V):
    """按包围盒定轴出机位：最长轴=身高(up)、次长=臂展(span)、最短=身体厚度(depth)。

    角色面朝 +depth。旧版把 +Z 当 front，出的图其实是**顶视图**——名字错、读数也跟着错。
    """
    lo = Vector((min(v.x for v in V), min(v.y for v in V), min(v.z for v in V)))
    hi = Vector((max(v.x for v in V), max(v.y for v in V), max(v.z for v in V)))
    c = (lo + hi) / 2.0
    ext = hi - lo
    order = sorted(range(3), key=lambda i: -ext[i])
    ax = []
    for pos in range(3):
        v = Vector((0.0, 0.0, 0.0))
        v[order[pos]] = 1.0
        ax.append(v)
    up, span, depth = ax
    views = {"front": depth, "back": -depth, "left": span,
             "right": -span, "top": up, "bottom": -up}
    return c, ext[order[0]], views, up


def place_cam(cam, c, d, dist, up):
    """机位：相机沿 +d 方向放到 c+d*dist，光轴指向 c，图像上方向 = 世界 +Z（顶/底视图改 +Y）。

    不用 to_track_quat 猜 up：直接搭旋转矩阵，图像是否竖着由 up 决定，先钉死再出图。
    """
    from mathutils import Matrix
    zc = d.normalized()                       # 相机 +Z（朝后）
    up = Vector(up)
    if abs(zc.dot(up)) > 0.99:                # 顶/底视图：换一根与光轴不平行的上方向
        up = Vector((0.0, 1.0, 0.0)) if abs(zc.y) < 0.9 else Vector((1.0, 0.0, 0.0))
    xc = up.cross(zc).normalized()
    yc = zc.cross(xc).normalized()
    m = Matrix((xc, yc, zc)).transposed().to_4x4()
    m.translation = c + zc * dist
    cam.matrix_world = m


def _render(src, V, F, outdir, tag):
    """开/关背面剔除各出一组视图，供像素级对比（只做证据，不判）。"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    me = bpy.data.meshes.new("bf")
    me.from_pydata([tuple(v) for v in V], [], [tuple(f) for f in F])
    me.validate()
    obj = bpy.data.objects.new("bf", me)
    bpy.context.collection.objects.link(obj)
    for p in me.polygons:
        p.use_smooth = False

    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "FLAT"
    sc.display.shading.color_type = "SINGLE"
    sc.display.shading.single_color = (0.75, 0.75, 0.78)
    sc.render.resolution_x, sc.render.resolution_y = 640, 640
    sc.render.film_transparent = True        # alpha 当剪影，像素差只算角色
    w = bpy.data.worlds.new("w")
    w.color = (0.10, 0.10, 0.12)
    sc.world = w

    cam_d = bpy.data.cameras.new("c")
    cam_d.type = "ORTHO"
    cam_d.clip_start = 1e-4
    cam_d.clip_end = 100.0
    cam = bpy.data.objects.new("c", cam_d)
    bpy.context.collection.objects.link(cam)
    sc.camera = cam

    c, size, views, up = view_setup(V)
    cam_d.ortho_scale = size * 1.15
    for name, d in views.items():
        place_cam(cam, c, d, size * 3.0, up)
        for tag2, on in (("cull_on", True), ("cull_off", False)):
            sc.display.shading.show_backface_culling = on
            sc.render.filepath = os.path.join(outdir, "%s_%s_%s.png" % (tag, name, tag2))
            bpy.ops.render.render(write_still=True)
    print("BF 渲染 → %s（%s × cull_on/off）" % (outdir, "/".join(views)))


def pair_probe(src, faces_json, outdir, tag, reach_mm=6.0):
    """沿 ±法向找「最近的另一张面」：距离 + 是否反向 —— 判「薄片双层配对」。

    这是「内层反绕」与「双层里料」的分界：内层里料在 +n 侧（面的正前方）总能撞到一张
    法向相反、距离 0.3–3 mm 的面；真反绕的外露片则前方是空的（撞到远处的东西或什么都不撞）。
    """
    V, F = load_obj(src)
    with open(faces_json, "r", encoding="utf-8") as f:
        want = [int(x) for x in json.load(f)["faces"]]
    tri, tri_of = [], []
    for fi, f in enumerate(F):
        for i in range(1, len(f) - 1):
            tri.append((f[0], f[i], f[i + 1]))
            tri_of.append(fi)
    bvh = BVHTree.FromPolygons([tuple(v) for v in V], tri, all_triangles=True, epsilon=0.0)
    reach = reach_mm / 1000.0

    rows = []
    for fi in want:
        n = newell(V, f=F[fi])
        if n.length < 1e-14:
            continue
        nn = n.normalized()
        c = sum((V[i] for i in F[fi]), Vector((0.0, 0.0, 0.0))) / float(len(F[fi]))
        best = None
        for sgn, tag2 in ((1.0, "front"), (-1.0, "back")):
            loc, nor, idx, dist = bvh.ray_cast(c + nn * 1e-5 * sgn, nn * sgn, reach)
            if idx is None:
                continue
            j = tri_of[idx]
            if j == fi:
                continue
            nj = newell(V, F[j])
            nj = nj.normalized() if nj.length > 1e-14 else Vector((0, 0, 0))
            rec = {"side": tag2, "face": j, "dist_mm": round(dist * 1000.0, 3),
                   "dot": round(float(nj.dot(nn)), 3)}
            if best is None or rec["dist_mm"] < best["dist_mm"]:
                best = rec
        rows.append({"face": fi, "partner": best})

    near = [r for r in rows if r["partner"] and r["partner"]["dist_mm"] <= reach_mm]
    oppo = [r for r in near if r["partner"]["dot"] < -0.5]
    d = sorted(r["partner"]["dist_mm"] for r in near)
    res = {"src": os.path.abspath(src), "faces": len(rows), "reach_mm": reach_mm,
           "with_partner": len(near), "opposite_partner": len(oppo),
           "opposite_ratio": round(len(oppo) / max(len(rows), 1), 4),
           "dist_p50_mm": round(d[len(d) // 2], 3) if d else None,
           "dist_p90_mm": round(d[int(len(d) * 0.9)], 3) if d else None,
           "rows": rows if len(rows) <= 600 else rows[:600]}
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "%s_pair.json" % tag)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("PP %-10s %4d 面 | 正前方有配对 %4d (%.1f%%) | 其中反向 %4d (%.1f%%) | 间距 p50 %s / p90 %s mm"
          % (tag, len(rows), len(near), 100.0 * len(near) / max(len(rows), 1),
             len(oppo), 100.0 * len(oppo) / max(len(rows), 1),
             res["dist_p50_mm"], res["dist_p90_mm"]))
    print("PP → %s" % path)
    return res

def main():
    kv = _kv(_argv())
    src, outdir, tag = kv.get("src"), kv.get("outdir"), kv.get("tag", "x")
    if not (src and outdir):
        print("backface_probe: 需要 --src --outdir")
        return 2
    if kv.get("pair"):
        pair_probe(src, kv["pair"], outdir, tag, float(kv.get("reach_mm", 6.0)))
        return 0
    return probe(src, outdir, tag, int(kv.get("dirs", 12)),
                 kv.get("codes"), bool(int(kv.get("render", "0"))))


if __name__ == "__main__":
    raise SystemExit(main())