# -*- coding: utf-8 -*-
"""normal_path_probe.py — T21-b：面绕序翻转对「法线路径」的影响（三种操作分开归因）

## 为什么单独做这一条

`backface_probe` 已经证明：v4 那批 I 面开背面剔除几乎不掉像素 —— **渲染路径不影响**。
但渲染不是资产的全部消费方：法线烘焙 / AO / 厚度 / 后续平滑着色都吃**顶点法线**，
而顶点法线是由**面绕序**算出来的。翻面在法线路径上到底动了什么，必须单独测。

## 四个体，三种操作分开归因

    A  = 原资产
    Ap = 原资产 + 把 A 自己的顶点法线钉成自定义法线（**对照**：量「钉法线」本身有没有副作用）
    B  = 反绕序 + **重算法线**（多数工具的默认行为）
    Bp = 反绕序 + **钉住原法线**（等价于「只反绕序、法线不动」）

    A vs Ap → 钉法线这个动作的噪声本底（必须≈0，否则后面的差别没法归因）
    A vs B  → 翻面带来的**全部**影响
    A vs Bp → 只动绕序、不动法线时的残余

## 读数

1. 顶点法线夹角 Δ（度）：p50/p95/max + ≥5/15/45/90/150° 计数
2. 平滑着色渲染（Workbench STUDIO 光，alpha 当剪影）四视图像素差

## 用法

    blender -b --factory-startup -P _rigcheck/normal_path_probe.py -- \
        --src v4.obj --flip v4_flip.obj --outdir D --tag v4b [--render 1]

`--flip` 必须与 `--src` 顶点顺序一致、只改面绕序。
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector

VIEW_NAMES = ("front", "back", "left", "right")
CULL = ["0"]       # 背面剔除开关（--cull 1 时开；双面着色会翻转背面法线，两种口径必须分开量）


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


def load_obj(path, zup=True):
    vs, fs = [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                vs.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                fs.append([int(t.split("/")[0]) - 1 for t in line.split()[1:]])
    if zup:                                # OBJ 是 Y-up，转到 Z-up 才立得正
        vs = [(x, -z, y) for (x, y, z) in vs]
    return vs, fs


def view_setup(V):
    """最长轴=身高(up)、次长=臂展(span)、最短=身体厚度(depth)；角色面朝 +depth。"""
    lo = Vector((min(v[0] for v in V), min(v[1] for v in V), min(v[2] for v in V)))
    hi = Vector((max(v[0] for v in V), max(v[1] for v in V), max(v[2] for v in V)))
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


def build(name, V, F, pin=None):
    """建体；pin 给顶点法线列表时钉成自定义法线。返回 (mesh, 读回的顶点法线, 是否钉成功)。"""
    me = bpy.data.meshes.new(name)
    me.from_pydata(V, [], [tuple(f) for f in F])
    me.validate()
    bpy.context.collection.objects.link(bpy.data.objects.new(name, me))
    for p in me.polygons:
        p.use_smooth = True
    me.update()
    ok = None
    if pin is not None:
        try:
            me.normals_split_custom_set_from_vertices([tuple(n) for n in pin])
            me.update()
            ok = True
        except Exception as e:                             # noqa: BLE001
            ok = False
            print("NP 自定义法线设置失败：%r" % (e,))
    return me, [me.vertex_normals[i].vector.copy() for i in range(len(me.vertices))], ok


def setup_scene(V):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.studio_light = "Default"
    sc.display.shading.color_type = "SINGLE"
    sc.display.shading.single_color = (0.72, 0.72, 0.74)
    sc.display.shading.show_specular_highlight = True
    sc.display.shading.show_backface_culling = bool(int(CULL[0]))
    sc.display.shading.show_cavity = False
    sc.display.shading.show_shadows = False
    sc.render.resolution_x, sc.render.resolution_y = 640, 640
    sc.render.film_transparent = True          # alpha 当剪影，像素差只算角色
    w = bpy.data.worlds.new("w")
    w.color = (0.08, 0.08, 0.10)
    sc.world = w
    cam_d = bpy.data.cameras.new("c")
    cam_d.type = "ORTHO"
    cam_d.clip_start = 1e-4
    cam_d.clip_end = 100.0
    cam = bpy.data.objects.new("c", cam_d)
    bpy.context.collection.objects.link(cam)
    sc.camera = cam
    return sc, cam


def render_views(sc, cam, V, outdir, tag, body, which=VIEW_NAMES):
    c, size, views, up = view_setup(V)
    cam.data.ortho_scale = size * 1.15
    os.makedirs(outdir, exist_ok=True)
    for name in which:
        d = views[name]
        place_cam(cam, c, d, size * 3.0, up)
        sc.render.filepath = os.path.join(outdir, "%s_%s_%s.png" % (tag, name, body))
        bpy.ops.render.render(write_still=True)
def place_cam(cam, c, d, dist, up):
    """机位：相机沿 +d 方向放到 c+d*dist，光轴指向 c，图像上方向 = 世界 +Z（顶/底视图改 +Y）。

    不用 to_track_quat 猜 up：直接搭旋转矩阵，图像是否竖着由 up 决定，先钉死再出图。
    """
    from mathutils import Matrix
    zc = d.normalized()                       # 相机 +Z（朝后）
    up = Vector(up)
    if abs(zc.dot(up)) > 0.99:
        up = Vector((0.0, 1.0, 0.0)) if abs(zc.y) < 0.9 else Vector((1.0, 0.0, 0.0))
    xc = up.cross(zc).normalized()
    yc = zc.cross(xc).normalized()
    m = Matrix((xc, yc, zc)).transposed().to_4x4()
    m.translation = c + zc * dist
    cam.matrix_world = m


def ang(a, b):
    if a.length < 1e-12 or b.length < 1e-12:
        return None
    d = max(-1.0, min(1.0, a.normalized().dot(b.normalized())))
    return math.degrees(math.acos(d))


def stats(vals):
    v = sorted(x for x in vals if x is not None)
    if not v:
        return {"n": 0}
    n = len(v)

    def q(p):
        return round(v[min(n - 1, int(p * n))], 2)

    return {"n": n, "p50": q(0.5), "p95": q(0.95), "max": round(v[-1], 2),
            "ge5": sum(1 for x in v if x >= 5), "ge15": sum(1 for x in v if x >= 15),
            "ge45": sum(1 for x in v if x >= 45), "ge90": sum(1 for x in v if x >= 90),
            "ge150": sum(1 for x in v if x >= 150)}


def main():
    kv = _kv(_argv())
    src, flip = kv.get("src"), kv.get("flip")
    outdir, tag = kv.get("outdir"), kv.get("tag", "np")
    if not (src and flip and outdir):
        print("normal_path_probe: 需要 --src --flip --outdir")
        return 2
    do_render = int(kv.get("render", "1"))
    CULL[0] = kv.get("cull", "0")

    V, F = load_obj(src)
    Vf, Ff = load_obj(flip)
    same_geom = (len(V) == len(Vf)
                 and all(max(abs(V[i][k] - Vf[i][k]) for k in range(3)) < 1e-9
                         for i in range(len(V))))
    flipped = [i for i in range(min(len(F), len(Ff))) if F[i] != Ff[i]]
    touched = sorted({i for fi in flipped for i in F[fi]})
    print("NP 顶点 %d 面 %d | 副本顶点序一致 %s | 绕序不同 %d 面 / 受影响顶点 %d"
          % (len(V), len(F), same_geom, len(flipped), len(touched)))

    # A
    bpy.ops.wm.read_factory_settings(use_empty=True)
    meA, nA, _ = build("A", V, F)
    if do_render:
        sc, cam = setup_scene(V)
        render_views(sc, cam, V, outdir, tag, "A")
    # Ap：钉自己的法线（对照）
    bpy.ops.wm.read_factory_settings(use_empty=True)
    meAp, nAp, okAp = build("Ap", V, F, pin=nA)
    if do_render:
        sc, cam = setup_scene(V)
        render_views(sc, cam, V, outdir, tag, "Ap")
    # B：反绕序 + 重算
    bpy.ops.wm.read_factory_settings(use_empty=True)
    meB, nB, _ = build("B", V, Ff)
    if do_render:
        sc, cam = setup_scene(V)
        render_views(sc, cam, V, outdir, tag, "B")
    # Bp：反绕序 + 钉原法线
    bpy.ops.wm.read_factory_settings(use_empty=True)
    meBp, nBp, okBp = build("Bp", V, Ff, pin=nA)
    if do_render:
        sc, cam = setup_scene(V)
        render_views(sc, cam, V, outdir, tag, "Bp")

    res = {"src": os.path.abspath(src), "flip": os.path.abspath(flip),
           "contract": "T21-b/normal-path/2026-12-15",
           "faces": len(F), "verts": len(V), "same_vertex_order": bool(same_geom),
           "winding_changed_faces": len(flipped), "touched_vertices": len(touched),
           "pin_ok_Ap": okAp, "pin_ok_Bp": okBp,
           "views": list(VIEW_NAMES) if do_render else []}
    for name, arr in (("A_vs_Ap", nAp), ("A_vs_B", nB), ("A_vs_Bp", nBp)):
        res["delta_" + name] = stats([ang(nA[i], arr[i]) for i in range(len(V))])
        res["delta_" + name + "_touched"] = stats([ang(nA[i], arr[i]) for i in touched])
        s = res["delta_" + name + "_touched"]
        print("NP Δ%-8s 受影响顶点 p50 %s / p95 %s / max %s | ≥90° %s / ≥150° %s"
              % (name, s.get("p50"), s.get("p95"), s.get("max"), s.get("ge90"), s.get("ge150")))
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "%s_normal_path.json" % tag)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("NP → %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())