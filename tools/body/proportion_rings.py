# -*- coding: utf-8 -*-
"""proportion_rings.py — 腰围 / 臀围 / 腿长：先把量点画成光环，再谈调

**为什么**：比例"看着奇怪"没法直接改参数——先得把**量的是哪一圈**变成看得见的东西。
本工具在模型上套三组光环（torus），并给出三围与腿长的绝对值、占身高的比例：

    WAIST  红环   z 0.50–0.62 内半径最小的一圈（裙下腰最细处）
    HIP    蓝环   z 0.42–0.50 内半径最大的一圈（臀最宽处）
    LEG    绿环   裆高（两腿 y 间隙消失的高度）+ 踝上 20mm（腿长两端）

`--apply waist=520,hip=880` 时按目标围长做**径向平滑缩放**（整件顶点一起缩，
裙跟着走，权重按顶点序号不动），改完立刻重新量 + 重画光环，用于验证"选的值到了没有"。
腿长不动网格：它由骨架（股骨头 z）决定，改腿长必须动骨架，本工具只给读数。

用法：
    $RIGCHECK_BLENDER -b -P proportion_rings.py -- <model.glb|obj> [--out DIR] [--render DIR]
        [--apply waist=520,hip=880] [--waist-z 0.545] [--hip-z 0.470]
"""
import bpy
import sys
import json
import math
import pathlib
from mathutils import Vector
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402

WAIST_BAND = (0.50, 0.62)
HIP_BAND = (0.42, 0.50)
AXIS = Vector((0.01, 0.0))          # x, y 轴心（v8 实测）
RED = (0.85, 0.15, 0.15, 1)
BLUE = (0.15, 0.35, 0.85, 1)
GREEN = (0.15, 0.65, 0.25, 1)


def load(path):
    for o in list(bpy.data.objects):
        if o.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)
    if path.lower().endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
    else:
        bpy.ops.wm.obj_import(filepath=path)
    o = [x for x in bpy.context.scene.objects if x.type == "MESH"][0]
    o.select_set(True)
    bpy.context.view_layer.objects.active = o
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return o


def body_mask(o):
    """裙子/头发是衣服不是身体：量三围必须先把它们从顶点里剔掉，
    否则「臀围」量到的是裙摆外径、「裆高」量到的是裙壳过中线的高度（实测就是 0.461=裙檐）。"""
    gi = group_name_map(o)
    dom = []
    for v in o.data.vertices:
        b, bw = "", -1.0
        for g in v.groups:
            if g.weight > bw:
                bw, b = g.weight, gi.get(g.group, "")
        dom.append(b)
    bad = ("DEF-skirt", "DEF-hair", "DEF-braid")
    return [not d.startswith(bad) for d in dom]


def rings_at(vs, z0, z1, step=0.005):
    """按 z 切片量「单侧最大半径」与「该圈周长（椭圆近似）」。
    腿段两侧各算各的（两腿沿 Y 分开），躯干段整圈一起算。"""
    out = []
    z = z0
    while z <= z1 + 1e-9:
        band = [v for v in vs if abs(v.z - z) < step * 0.5]
        if band:
            ys = [v.y for v in band]
            split = (max(ys) - min(ys)) > 0.02 and any(abs(y) < 0.01 for y in ys)
            if split:
                for sg in (1, -1):
                    b2 = [v for v in band if v.y * sg > 0]
                    if b2:
                        r = max(math.hypot(v.x - AXIS.x, v.y - AXIS.y) for v in b2)
                        out.append((z, r, sg))
            else:
                r = max(math.hypot(v.x - AXIS.x, v.y - AXIS.y) for v in band)
                out.append((z, r, 0))
        z += step
    return out


def best_in(rows, z0, z1, mode):
    sel = [r for r in rows if z0 <= r[0] <= z1]
    if not sel:
        return None
    return (min if mode == "min" else max)(sel, key=lambda t: t[1])


def circumference(rows, z, tol=0.004):
    """该高度处周长：取该 z 的半径，按圆估（椭圆误差 <3%，只用于选值）"""
    sel = [r for r in rows if abs(r[0] - z) <= tol]
    if not sel:
        return None
    r = max(s[1] for s in sel)
    return 2 * math.pi * r


def crotch_z(vs):
    """裆高：从下往上扫，找「腿间 y 间隙消失」的最低 z"""
    zs = sorted({round(v.z, 3) for v in vs if v.z < 0.6})
    for z in zs:
        band = [v for v in vs if abs(v.z - z) < 0.003]
        if not band:
            continue
        ys = sorted(v.y for v in band)
        # 找是否有跨 y≈0 的空隙
        gaps = [(ys[i + 1] - ys[i], ys[i], ys[i + 1]) for i in range(len(ys) - 1)]
        if gaps and max(gaps)[0] < 0.012:
            return z
    return None


def make_ring(name, z, rx, ry, color, thick=0.004):
    bpy.ops.mesh.primitive_torus_add(major_radius=rx, minor_radius=thick,
                                     major_segments=64, minor_segments=8,
                                     location=(AXIS.x, AXIS.y, z))
    t = bpy.context.object
    t.name = name
    t.scale = (1.0, ry / max(rx, 1e-6), 1.0)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    m = bpy.data.materials.get("ring_" + name) or bpy.data.materials.new("ring_" + name)
    m.diffuse_color = color
    m.use_nodes = False
    t.data.materials.append(m)
    t.color = color
    return t


def shot(outdir, tag, cam_loc, cam_rot, ortho):
    cam = bpy.data.objects.get("RingCam")
    if cam is None:
        cd = bpy.data.cameras.new("RingCam")
        cam = bpy.data.objects.new("RingCam", cd)
        bpy.context.scene.collection.objects.link(cam)
        bpy.context.scene.camera = cam
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = ortho
    cam.location = cam_loc
    cam.rotation_euler = cam_rot
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "FLAT"
    sc.display.shading.color_type = "MATERIAL"
    sc.render.resolution_x = 520
    sc.render.resolution_y = 900
    sc.render.filepath = str(pathlib.Path(outdir) / ("ring_%s.png" % tag))
    bpy.ops.render.render(write_still=True)


def apply_scale(o, z, target_c, rows, band_half=0.06):
    """按目标周长做径向平滑缩放：|z−z0|<band_half 内线性权重，锥形过渡不外扩"""
    cur = circumference(rows, z)
    if not cur:
        return None
    k = target_c / cur
    for v in o.data.vertices:
        w = max(0.0, 1.0 - abs(v.co.z - z) / band_half)
        if w <= 0:
            continue
        f = 1.0 + (k - 1.0) * (0.5 - 0.5 * math.cos(math.pi * min(1.0, w * 1.6)))
        v.co.x = AXIS.x + (v.co.x - AXIS.x) * f
        v.co.y = AXIS.y + (v.co.y - AXIS.y) * f
    o.data.update()
    return k


def main():
    argv = _argv()
    src = argv[0]
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    rdir = argv[argv.index("--render") + 1] if "--render" in argv else None
    apply_spec = argv[argv.index("--apply") + 1] if "--apply" in argv else None
    wz = float(argv[argv.index("--waist-z") + 1]) if "--waist-z" in argv else None
    hz = float(argv[argv.index("--hip-z") + 1]) if "--hip-z" in argv else None

    o = load(src)
    vs_all = [o.matrix_world @ v.co for v in o.data.vertices]
    keep = body_mask(o)
    vs = [v for v, k in zip(vs_all, keep) if k]
    print("BODY 顶点 %d / 全体 %d（剔除裙/发）" % (len(vs), len(vs_all)))
    H = max(v.z for v in vs_all)
    print("H=%.3f 顶点=%d" % (H, len(vs)))

    rows = rings_at(vs, 0.10, 0.90)
    wz_, wr, _ = best_in(rows, *WAIST_BAND, "min")
    hz_, hr, _ = best_in(rows, *HIP_BAND, "max")
    if wz is not None:
        wz_ = wz
        wr = max(r[1] for r in rows if abs(r[0] - wz) < 0.004)
    if hz is not None:
        hz_ = hz
        hr = max(r[1] for r in rows if abs(r[0] - hz) < 0.004)
    cz = crotch_z(vs)
    print("WAIST z=%.3f r=%.1fmm 周长=%.0fmm (%.1f%%H)" % (
        wz_, wr * 1000, 2 * math.pi * wr * 1000, 2 * math.pi * wr / H * 100))
    print("HIP   z=%.3f r=%.1fmm 周长=%.0fmm (%.1f%%H)" % (
        hz_, hr * 1000, 2 * math.pi * hr * 1000, 2 * math.pi * hr / H * 100))
    print("CROTCH z=%.3f→腿长(裆到脚底)=%.0fmm (%.1f%%H)｜股骨头 0.450 起算=%.0fmm" % (
        cz, cz * 1000, cz / H * 100, 0.450 * 1000))

    if apply_spec:
        for kv in apply_spec.split(","):
            k, v = kv.split("=")
            tgt = float(v) / 1000.0
            if k == "waist":
                r = apply_scale(o, wz_, tgt, rows)
                print("APPLY waist 目标周长 %.0fmm 缩放×%.3f" % (float(v), r))
            elif k == "hip":
                r = apply_scale(o, hz_, tgt, rows)
                print("APPLY hip 目标周长 %.0fmm 缩放×%.3f" % (float(v), r))
        vs = [v for v, k in zip([o.matrix_world @ v.co for v in o.data.vertices], keep) if k]
        rows = rings_at(vs, 0.10, 0.90)
        print("AFTER WAIST 周长=%.0fmm｜HIP 周长=%.0fmm" % (
            circumference(rows, wz_) * 1000, circumference(rows, hz_) * 1000))

    if rdir:
        pathlib.Path(rdir).mkdir(parents=True, exist_ok=True)
        for ob in [x for x in bpy.context.scene.objects if x.name.startswith("RING")]:
            bpy.data.objects.remove(ob, do_unlink=True)
        # 腿段各画各的：整圈跨过两腿会穿过裆部（第一版就画成了一条横杠）
        ys = [v.y for v in vs if abs(v.z - 0.09) < 0.02]
        yleg = max(ys) * 0.6 if ys else 0.075
        for tag, sg in (("L", 1), ("R", -1)):
            make_ring("RING_ankle" + tag, 0.09, 0.062, 0.050, GREEN, thick=0.003)
            bpy.context.object.location.y = sg * yleg
            make_ring("RING_crotch" + tag, cz, 0.070, 0.060, GREEN, thick=0.003)
            bpy.context.object.location.y = sg * yleg
        make_ring("RING_waist", wz_, wr * 1.02, wr * 0.80, RED)
        make_ring("RING_hip", hz_, hr * 1.02, hr * 0.82, BLUE)

        shot(rdir, "front", (2.6, 0.0, 0.5), (math.radians(90), 0, math.radians(90)), 1.15)
        shot(rdir, "side", (0.0, -2.6, 0.5), (math.radians(90), 0, 0), 1.15)

        # 剥衣版：裙/发遮住腰臀线，必须给一张身体本体的同机位
        body = o.copy()
        body.data = o.data.copy()
        bpy.context.scene.collection.objects.link(body)
        bm = [i for i, k in enumerate(keep) if not k]
        import bmesh as _bm
        me = body.data
        b = _bm.new()
        b.from_mesh(me)
        b.verts.ensure_lookup_table()
        _bm.ops.delete(b, geom=[b.verts[i] for i in bm], context="VERTS")
        b.to_mesh(me)
        b.free()
        o.hide_render = True
        for ob in [x for x in bpy.context.scene.objects if x.name.startswith("RING")]:
            ob.hide_render = False
        shot(rdir, "body_front", (2.6, 0.0, 0.5), (math.radians(90), 0, math.radians(90)), 1.15)
        shot(rdir, "body_side", (0.0, -2.6, 0.5), (math.radians(90), 0, 0), 1.15)
        o.hide_render = False

    if outdir:
        p = pathlib.Path(outdir)
        p.mkdir(parents=True, exist_ok=True)
        write_json(p / "proportion_rings.json", {
            "H": round(H, 3),
            "waist": {"z": round(wz_, 3), "r_mm": round(wr * 1000, 1),
                      "circ_mm": round(2 * math.pi * wr * 1000, 0),
                      "pct_H": round(2 * math.pi * wr / H * 100, 1)},
            "hip": {"z": round(hz_, 3), "r_mm": round(hr * 1000, 1),
                    "circ_mm": round(2 * math.pi * hr * 1000, 0),
                    "pct_H": round(2 * math.pi * hr / H * 100, 1)},
            "crotch": {"z": round(cz, 3), "leg_mm": round(cz * 1000, 0),
                       "pct_H": round(cz / H * 100, 1)},
            "profile": [[round(z, 3), round(r * 1000, 1)] for z, r, sg in rows if sg == 0]}, indent=1)
        print("JSON", p / "proportion_rings.json")


if __name__ == "__main__":
    main()
