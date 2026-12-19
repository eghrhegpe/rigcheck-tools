#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/viewer/apply_align_card.py — 把 align-workbench 导出的卡落到 Blender（通用版）。

    bpyenv/bin/python _rigcheck/apply_align_card.py \
        --card card.json --head-obj 头.obj --body-obj 身.obj \
        --out out.blend [--glb] [--no-render] [--hair-fix]

卡的消费口径（**只用 raw 块**）：
    p_world = raw.s * p_src + raw.dz      # p_src = 原始 OBJ 坐标
    x/y 平移：raw.dx_mm / raw.dy_mm
旧卡没有 raw 时，按 base + incremental 现算（绕 anchor.z 缩放），并打警告。

不焊、不猜环：接缝数据只打印，是否焊接由 U1d 决定（55mm 缝硬焊=拉伸面）。
"""
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import argparse, json, os, math
import bpy
from mathutils import Matrix
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import read_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402



def _fail(msg):
    print(msg, file=_sys.stderr)
    raise SystemExit(2)

def load_obj(path):
    bpy.ops.wm.obj_import(filepath=path)
    o = [o for o in bpy.context.selected_objects if o.type == 'MESH'][0]
    o.data.transform(o.matrix_world)
    o.matrix_world = Matrix.Identity(4)
    return o


def raw_from_card(c):
    if c.get("raw") and "s" in c["raw"]:
        r = c["raw"]
        return float(r["s"]), float(r.get("dz_mm", 0)) / 1000.0, \
               float(r.get("dy_mm", 0)) / 1000.0, float(r.get("dx_mm", 0)) / 1000.0, "raw"
    b, inc, a = c["base"], c["incremental"], c["anchor"]
    s = float(b["s"]) * float(inc["s"])
    dz = a["z"] * (1 - float(inc["s"])) + float(inc["s"]) * float(b["dz_mm"]) / 1000.0 + float(inc["dz_mm"]) / 1000.0
    print("!! 卡里没有 raw 块：按 base+incremental 现算，注意不要二次叠烘焙位")
    return s, dz, float(inc.get("dy_mm", 0)) / 1000.0, float(inc.get("dx_mm", 0)) / 1000.0, "derived"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--card", required=True)
    ap.add_argument("--head-obj", required=True)
    ap.add_argument("--body-obj", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--glb", action="store_true")
    ap.add_argument("--no-render", action="store_true")
    ap.add_argument("--hair-fix", action="store_true", help="刘海下沿上提（尚未实现；开启即报错退出，不静默空操作）")
    ap.add_argument("--tex-head")
    ap.add_argument("--tex-body")
    # 仓库约定 `script -- <args>`：经 Blender -P 调用时 sys.argv 前面还有 blender 自己的参数；
    # 直接 `bpyenv/bin/python script.py --card ...` 调用则没有 `--`，退回 sys.argv[1:]。
    payload = _argv()
    a = ap.parse_args(payload if payload else None)

    if a.hair_fix:
        _fail("apply_align_card: --hair-fix 尚无资产级实现（旧版为空操作会让人误以为已修刘海）；"
                         "请关闭该开关或先在资产专用脚本里实现后再调用")
    card = read_json(a.card)
    s, dz, dy, dx, src = raw_from_card(card)
    print("card %s  s=%.4f dz=%.4f dy=%+.4f dx=%+.4f  [%s]" % (card.get("asset", "?"), s, dz, dy, dx, src))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    body = load_obj(a.body_obj)
    head = load_obj(a.head_obj)

    if a.tex_head and a.tex_body:
        def tex(o, nm, jpg):
            img = bpy.data.images.load(jpg)
            m = bpy.data.materials.new(nm); m.use_nodes = True
            b = m.node_tree.nodes["Principled BSDF"]
            t = m.node_tree.nodes.new("ShaderNodeTexImage"); t.image = img
            m.node_tree.links.new(t.outputs["Color"], b.inputs["Base Color"])
            o.data.materials.append(m)
        tex(head, "head_base", a.tex_head)
        tex(body, "body_base", a.tex_body)

    head.scale = (s, s, s)
    head.location = (dx, dy, dz)
    bpy.context.view_layer.update()

    hz = [(head.matrix_world @ v.co).z for v in head.data.vertices]
    bz = [v.co.z for v in body.data.vertices]
    print("HEAD z %.4f..%.4f   BODY z %.4f..%.4f" % (min(hz), max(hz), min(bz), max(bz)))
    print("头顶 %.1f mm  身高 %.1f mm" % (max(hz) * 1000, (max(hz) - min(bz)) * 1000))

    # 骨架：默认六段躯干（可改，但先给一个能跑的）
    ad = bpy.data.armatures.new("rig"); arm = bpy.data.objects.new("rig", ad)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    # 通用比例：以实际落地高度 [zmin,zmax] 归一，不假定脚底在 z=0 或身高=1
    zmin = min(min(bz), min(hz))
    zmax = max(max(hz), max(bz))
    span = max(zmax - zmin, 1e-6)
    spec = [("root", 0.0, 0.10, None), ("hips", 0.44, 0.56, "root"), ("spine", 0.56, 0.72, "hips"),
            ("chest", 0.72, 0.86, "spine"), ("neck", 0.86, 0.98, "chest"), ("head", 0.98, 1.0, "neck")]
    for n, fb, ft, p in spec:
        zb = zmin + fb * span
        zt = zmax if n == "head" else zmin + ft * span
        b = ad.edit_bones.new(n); b.head = (0, 0, zb); b.tail = (0, 0, max(zt, zb + 0.005 * span))
        if p: b.parent = ad.edit_bones[p]
    bpy.ops.object.mode_set(mode='OBJECT')

    bpy.ops.object.select_all(action='DESELECT'); body.select_set(True); arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type='ARMATURE_AUTO')

    for n in ("head", "neck", "chest"):
        if n not in head.vertex_groups:
            head.vertex_groups.new(name=n)
    head.vertex_groups["head"].add([v.index for v in head.data.vertices], 1.0, 'REPLACE')
    bpy.ops.object.select_all(action='DESELECT'); head.select_set(True); arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.parent_set(type='ARMATURE_NAME')

    meta = dict(card_asset=card.get("asset"), raw_s=s, raw_dz_mm=dz * 1000, dy_mm=dy * 1000,
                dx_mm=dx * 1000, seam_from_card=card.get("seam_mm"), welded=False,
                source=src, note="按卡位摆放，未焊接")
    head["split_meta"] = json.dumps(meta)

    if not a.no_render:
        sc = bpy.context.scene
        sc.render.engine = 'BLENDER_EEVEE'
        sc.render.film_transparent = True
        sc.render.resolution_x, sc.render.resolution_y = 900, 1200
        cd = bpy.data.cameras.new("cam"); cam = bpy.data.objects.new("cam", cd)
        sc.collection.objects.link(cam); sc.camera = cam
        cd.type = 'ORTHO'; cd.ortho_scale = 1.42
        cam.location = (3, 0, 0.6); cam.rotation_euler = (math.radians(90), 0, math.radians(90))
        k = bpy.data.lights.new("key", 'AREA'); k.energy = 900; k.size = 3
        ko = bpy.data.objects.new("key", k); sc.collection.objects.link(ko)
        ko.location = (2.2, -2.2, 2.2); ko.rotation_euler = (math.radians(55), 0, math.radians(45))
        f = bpy.data.lights.new("fill", 'AREA'); f.energy = 350; f.size = 4
        fo = bpy.data.objects.new("fill", f); sc.collection.objects.link(fo)
        fo.location = (2.5, 2.5, 1.0); fo.rotation_euler = (math.radians(100), 0, math.radians(-135))
        sc.render.filepath = os.path.splitext(a.out)[0] + "_front.png"
        bpy.ops.render.render(write_still=True)

    bpy.ops.wm.save_as_mainfile(filepath=a.out)
    if a.glb:
        bpy.ops.object.select_all(action='DESELECT')
        for o in bpy.data.objects:
            if o.type in {'MESH', 'ARMATURE'}: o.select_set(True)
        bpy.ops.export_scene.gltf(filepath=os.path.splitext(a.out)[0] + ".glb",
                                  export_format='GLB', use_selection=True, export_animations=False)
    print("saved", a.out)


if __name__ == "__main__":
    main()
