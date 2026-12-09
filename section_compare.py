# -*- coding: utf-8 -*-
"""section_compare.py — 在一件网格上「横切一刀」，从上往下拍切口（撕裂可视化）。

    blender -b x.blend --python section_compare.py -- \
        --part cloth_top --z 0.78 --bone DEF-spine.004 --deg -30 --out p.png \
        [--collapse] [--scale 0.34]

为什么要有（2026-12-09）：闸门只给数字，`4.43× → 1.86×` 看不出「怎么坏的」。
把布料沿水平面切掉上半、把切口封上、从上往下拍，撕裂处会直接**飞出一圈尖刺/翻折面片**，
不撕的地方就是干净的一圈椭圆。这就是「横截面」这一眼。

口径：
- 姿势用 `pose_util.mute/set_world`（rigify 的 COPY_TRANSFORMS 会盖掉直接摆骨）。
- 切开的是**摆完姿势后的求值网格**（不是 rest），所以看到的是该姿势下真实撕裂。
- `--collapse` 先把多段 B-Bone 折成单段（== LBS/引擎），用来和作者骨架对照。
- 默认只显示切出来的那一件；`--show-all` 保留其余网格当参照（会挡视线，慎用）。
"""
import sys
import bmesh
from pathlib import Path

import bpy

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import pose_util  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402


def _main_armature():
    """绑网格最多的那根骨架（Rigify 件里 Metarig 常排在前面且不绑网格）。"""
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return None
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                      if m.type == "MESH" and m.parent == a))


def main() -> int:
    o = parse_kv_argv()
    part = str(o.get("part", "cloth_top"))
    zcut = float(o.get("z", 0.78))
    bone = str(o.get("bone", ""))
    deg = float(o.get("deg", 0.0))
    out = str(o.get("out", ""))
    if not out:
        print("section 需要 --out", file=sys.stderr)
        return 2

    arm = _main_armature()
    if arm is None:
        print("section 找不到骨架", file=sys.stderr)
        return 2
    if "collapse" in o:
        n = sum(1 for b in arm.data.bones if b.bbone_segments > 1)
        for b in arm.data.bones:
            if b.bbone_segments > 1:
                b.bbone_segments = 1
        print("SECTION collapse B-Bone %d 根" % n)

    if bone:
        pose_util.unmute_all()
        pb = arm.pose.bones.get(bone)
        if pb is None:
            print("section 找不到骨 %s" % bone, file=sys.stderr)
            return 2
        pose_util.mute(pb)
        pose_util.set_world(pb, "x", deg)
    bpy.context.view_layer.update()

    tgt = bpy.data.objects.get(part)
    if tgt is None or tgt.type != "MESH":
        print("section 找不到件 %s" % part, file=sys.stderr)
        return 2

    dg = bpy.context.evaluated_depsgraph_get()
    me = bpy.data.meshes.new_from_object(tgt.evaluated_get(dg))
    cut = bpy.data.objects.new("SECTION_CUT", me)
    bpy.context.scene.collection.objects.link(cut)
    cut.matrix_world = tgt.matrix_world.copy()

    bm = bmesh.new()
    bm.from_mesh(me)
    res = bmesh.ops.bisect_plane(
        bm, geom=list(bm.verts) + list(bm.edges) + list(bm.faces),
        plane_co=(0.0, 0.0, zcut), plane_no=(0.0, 0.0, 1.0), clear_outer=True)
    cut_edges = [e for e in res["geom_cut"] if isinstance(e, bmesh.types.BMEdge)]
    if cut_edges:
        bmesh.ops.holes_fill(bm, edges=cut_edges, sides=0)
    bm.to_mesh(me)
    bm.free()
    cut.color = (1.0, 0.30, 0.30, 1.0)

    show_all = "show-all" in o
    for m in bpy.data.objects:
        if m.type == "MESH":
            m.hide_render = (m is not cut) if not show_all else False

    sc = bpy.context.scene
    cam = bpy.data.objects.get("SECTION_CAM")
    if cam is None:
        cd = bpy.data.cameras.new("SECTION_CAM")
        cam = bpy.data.objects.new("SECTION_CAM", cd)
        sc.collection.objects.link(cam)
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = float(o.get("scale", 0.34))
    cam.location = (0.0, 0.0, zcut + 1.0)
    cam.rotation_euler = (0.0, 0.0, 0.0)
    sc.camera = cam

    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "OBJECT"
    sc.render.resolution_x = int(o.get("px", 620))
    sc.render.resolution_y = int(o.get("px", 620))
    sc.render.filepath = out
    bpy.ops.render.render(write_still=True)
    print("SECTION %s z=%.3f %s %s%.0f -> %s"
          % (part, zcut, bone or "-", "" if not bone else "x", deg, out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
