# -*- coding: utf-8 -*-
"""face_probe.py — 指定面号的特写证据（Blender 无头，只出图，不判定）

## 它解决什么

`quad_orient` 报「这些四边面负面积过半」，但那只是**读数**。要判断那到底是真折叠、
是接缝、还是双层面残留，必须看图。本工具按面号出一张局部补丁图：

    红  = 靶面本身
    浅灰 = 1 环邻面（看清它和邻居怎么接的）
    深灰 = 2 环邻面（看清局部曲率方向）

两个视角：沿靶面法向的正视图（看折叠/重叠）+ 偏离 40° 的斜视图（看起伏深度）。
**不做任何判定**，也不写 pass/fail——判决在人（矩阵 §七：AI 不决定验什么，也不替人判）。

## 为什么自己解析 OBJ 而不用 obj_import

面号必须与 `quad_orient` 报的号**逐位一致**。导入器会按材质/对象拆分并重排面序，
一旦重排，图上的红面就不是读数里的那张面了。这里直接解析 v/f、用 `from_pydata` 建网格，
面序与文件一致。

## 用法

    blender -b --factory-startup -P _rigcheck/face_probe.py -- \
        --src x.obj --faces-file faces.json --outdir D --tag v3 [--rings 2] [--res 720x540]

`faces.json`：`{"faces": [123, 456], "note": "..."}`（只取前 `--max` 张，默认 12）。
输出：`<tag>_f<面号>_n.png`（正视）、`<tag>_f<面号>_o.png`（斜视）、`<tag>_probe.json`（相机与统计）。
"""
import json
import math
import os
import sys

import bpy
from mathutils import Vector


def _argv_after_ddash():
    argv = sys.argv
    return argv[argv.index("--") + 1:] if "--" in argv else []


def _kv(argv):
    out, i = {}, 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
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
    """→ (verts[(x,y,z)], faces[[idx...]])，面序与文件一致。"""
    verts, faces = [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                idx = []
                for tok in line.split()[1:]:
                    idx.append(int(tok.split("/")[0]) - 1)
                if len(idx) >= 3:
                    faces.append(idx)
    return verts, faces


def ring_faces(faces, seed, rings):
    """与 seed 通过共享边连通的 rings 环面集合（含 seed）。"""
    edge_map = {}
    for fi, f in enumerate(faces):
        k = len(f)
        for i in range(k):
            a, b = f[i], f[(i + 1) % k]
            edge_map.setdefault((a, b) if a < b else (b, a), []).append(fi)
    got = {seed}
    frontier = [seed]
    for _ in range(int(rings)):
        nxt = []
        for fi in frontier:
            f = faces[fi]
            k = len(f)
            for i in range(k):
                a, b = f[i], f[(i + 1) % k]
                for g in edge_map.get((a, b) if a < b else (b, a), ()):
                    if g not in got:
                        got.add(g)
                        nxt.append(g)
        frontier = nxt
    return got


def face_normal(verts, f):
    n = Vector((0.0, 0.0, 0.0))
    k = len(f)
    for i in range(k):
        a = Vector(verts[f[i]])
        b = Vector(verts[f[(i + 1) % k]])
        n += a.cross(b)
    if n.length < 1e-12:
        return Vector((0.0, 0.0, 1.0))
    return n.normalized()


def face_center(verts, f):
    c = Vector((0.0, 0.0, 0.0))
    for i in f:
        c += Vector(verts[i])
    return c / float(len(f))


def make_mesh(verts, faces, colors):
    me = bpy.data.meshes.new("probe")
    me.from_pydata([Vector(v) for v in verts], [], faces)
    me.validate()
    for color in set(colors):
        mat = bpy.data.materials.new("m_%02x%02x%02x" % tuple(int(c * 255) for c in color))
        mat.diffuse_color = (color[0], color[1], color[2], 1.0)
        me.materials.append(mat)
    order = {}
    for mi, mat in enumerate(me.materials):
        order[tuple(round(c, 4) for c in mat.diffuse_color[:3])] = mi
    for poly, color in zip(me.polygons, colors):
        poly.material_index = order[tuple(round(c, 4) for c in color)]
    obj = bpy.data.objects.new("probe", me)
    bpy.context.collection.objects.link(obj)
    return obj


def setup_render(res_x, res_y):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "MATERIAL"
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = "BOTH"
    scene.display.shading.show_shadows = False
    scene.render.resolution_x = res_x
    scene.render.resolution_y = res_y
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    world = bpy.data.worlds.new("w")
    world.color = (0.12, 0.12, 0.13)
    scene.world = world
    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = "ORTHO"
    # 白模尺度是「整件 1.5」，靶面半径常只有 4–8 mm；默认 clip_start=0.1 会把整个补丁裁掉
    cam_data.clip_start = 1e-5
    cam_data.clip_end = 100.0
    cam = bpy.data.objects.new("cam", cam_data)
    bpy.context.collection.objects.link(cam)
    scene.camera = cam
    return cam


def aim(cam, center, direction, radius, margin=1.45):
    cam.location = center + direction * (radius * 4.0)
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = (-direction).to_track_quat("-Z", "Y")
    cam.data.ortho_scale = max(radius * 2.0 * margin, 1e-3)



def _bbox(verts, face_ids, faces):
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for fi in face_ids:
        for vi in faces[fi]:
            v = Vector(verts[vi])
            for k in range(3):
                lo[k] = min(lo[k], v[k])
                hi[k] = max(hi[k], v[k])
    return lo, hi


def main_block(kv, verts, faces, res_x, res_y):
    """整块一图：红/蓝两色标出同一张片的两侧，四视图 + 块特写。"""
    outdir = kv["outdir"]
    tag = kv.get("tag", "block")
    with open(kv["faces_file"], "r", encoding="utf-8") as f:
        sel = json.load(f)
    set_a = [int(x) for x in sel.get("faces", [])]
    set_b = [int(x) for x in sel.get("faces2", [])]
    if not set_a:
        print("face_probe --block: faces 为空")
        return 2
    red, blue, grey = (0.95, 0.15, 0.15), (0.20, 0.45, 0.95), (0.62, 0.62, 0.65)
    colors = [grey] * len(faces)
    for fi in set_a:
        if 0 <= fi < len(faces):
            colors[fi] = red
    for fi in set_b:
        if 0 <= fi < len(faces):
            colors[fi] = blue

    bpy.ops.wm.read_factory_settings(use_empty=True)
    cam = setup_render(res_x, res_y)
    obj = make_mesh(verts, faces, colors)

    lo, hi = _bbox(verts, set_a, faces)
    c = (lo + hi) * 0.5
    radius = max((hi - lo).length * 0.5, 1e-3)
    mlo, mhi = _bbox(verts, range(len(faces)), faces)
    mc = (mlo + mhi) * 0.5
    mradius = max((mhi - mlo).length * 0.5, 1e-3)

    views = {"front": Vector((1, 0, 0)), "back": Vector((-1, 0, 0)),
             "left": Vector((0, 0, 1)), "right": Vector((0, 0, -1)),
             "top": Vector((0, 1, 0)), "bottom": Vector((0, -1, 0))}
    out = []
    for name, d in views.items():
        for frame, (cc, rr) in (("whole", (mc, mradius)), ("block", (c, radius))):
            aim(cam, cc, d, rr, margin=1.25)
            path = os.path.join(outdir, "%s_%s_%s.png" % (tag, frame, name))
            bpy.context.scene.render.filepath = path
            bpy.ops.render.render(write_still=True)
            out.append(os.path.basename(path))
    report = {"src": os.path.abspath(kv["src"]), "tag": tag, "mode": "block",
              "faces": len(set_a), "faces2": len(set_b), "obj_faces": len(faces),
              "block_center": [round(x, 4) for x in c], "block_radius": round(radius, 5),
              "images": out}
    with open(os.path.join(outdir, "%s_probe.json" % tag), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("face_probe --block: %d 张（红 %d / 蓝 %d）→ %s"
          % (len(out), len(set_a), len(set_b), outdir))
    return 0


def main():
    kv = _kv(_argv_after_ddash())
    src = kv.get("src")
    faces_file = kv.get("faces_file")
    outdir = kv.get("outdir")
    tag = kv.get("tag", "probe")
    rings = int(kv.get("rings", 2))
    maxn = int(kv.get("max", 12))
    res = kv.get("res", "720x540")
    res_x, res_y = [int(x) for x in res.lower().split("x")]
    if not (src and faces_file and outdir):
        print("face_probe: 需要 --src --faces-file --outdir")
        return 2
    os.makedirs(outdir, exist_ok=True)

    verts, faces = load_obj(src)
    with open(faces_file, "r", encoding="utf-8") as f:
        sel = json.load(f)
    seeds = [int(x) for x in sel.get("faces", [])][:maxn]

    if kv.get("block"):
        return main_block(kv, verts, faces, res_x, res_y)

    bpy.ops.wm.read_factory_settings(use_empty=True)
    cam = setup_render(res_x, res_y)

    report = {"src": os.path.abspath(src), "tag": tag, "faces": [], "obj_faces": len(faces)}
    for seed in seeds:
        if not (0 <= seed < len(faces)):
            report["faces"].append({"face": seed, "error": "out_of_range"})
            continue
        keep = ring_faces(faces, seed, rings)
        ring1 = ring_faces(faces, seed, 1)
        patch = sorted(keep)
        remap, sub_verts = {}, []
        sub_faces, colors = [], []
        for fi in patch:
            poly = []
            for vi in faces[fi]:
                if vi not in remap:
                    remap[vi] = len(sub_verts)
                    sub_verts.append(verts[vi])
                poly.append(remap[vi])
            sub_faces.append(poly)
            if fi == seed:
                colors.append((0.95, 0.15, 0.15))       # 靶面
            elif fi in ring1:
                colors.append((0.80, 0.80, 0.80))       # 1 环
            else:
                colors.append((0.45, 0.45, 0.48))       # 2 环

        for obj in list(bpy.data.objects):
            if obj.type == "MESH":
                bpy.data.objects.remove(obj, do_unlink=True)
        obj = make_mesh(sub_verts, sub_faces, colors)

        n = face_normal(verts, faces[seed])
        c = face_center(verts, faces[seed])
        radius = 0.0
        for vi in faces[seed]:
            radius = max(radius, (Vector(verts[vi]) - c).length)
        radius = max(radius, 1e-4) * (1.0 + 0.6 * min(rings, 2))

        views = {"n": n}
        tangent = Vector((0.0, 0.0, 1.0)).cross(n)
        if tangent.length < 1e-6:
            tangent = Vector((1.0, 0.0, 0.0)).cross(n)
        tangent.normalize()
        oblique = (n + tangent * math.tan(math.radians(40.0))).normalized()
        views["o"] = oblique

        for suffix, direction in views.items():
            aim(cam, c, direction, radius)
            out = os.path.join(outdir, "%s_f%05d_%s.png" % (tag, seed, suffix))
            bpy.context.scene.render.filepath = out
            bpy.ops.render.render(write_still=True)

        report["faces"].append({"face": seed, "patch_faces": len(patch),
                                "center": [round(x, 4) for x in c],
                                "normal": [round(x, 4) for x in n],
                                "radius": round(radius, 5)})

    path = os.path.join(outdir, "%s_probe.json" % tag)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print("face_probe: %d 张面上图 → %s（%s）" % (len(seeds), outdir, path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())