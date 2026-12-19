# -*- coding: utf-8 -*-
"""anim_shots.py — 把动画逐帧出图（front ortho），拼成一条 walk / idle 对比带

用法：
    $RIGCHECK_BLENDER -b -P anim_shots.py -- <animated.glb> <outdir> [--frames walk:0,6,12,18 idle:0,24]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import sys
import os
import math
import mathutils


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src, outdir = argv[0], argv[1]
    spec = argv[argv.index("--frames") + 1] if "--frames" in argv else "walk:0,6,12,18 idle:0,24"
    # 默认侧视：走/跑的前后摆沿 X，正视相机沿 X 看会把 stride 压平（§11.40 的坑）。
    view = argv[argv.index("--view") + 1] if "--view" in argv else "side"
    allow_front = "--allow-front" in argv
    os.makedirs(outdir, exist_ok=True)

    for o in list(bpy.data.objects):
        if o.type in ("MESH", "ARMATURE"):
            bpy.data.objects.remove(o, do_unlink=True)
    bpy.ops.import_scene.gltf(filepath=src)
    meshes = [x for x in bpy.context.scene.objects if x.type == "MESH"]
    if not meshes:
        print("anim_shots: 场景里没有网格", file=sys.stderr)
        raise SystemExit(2)
    ao = next((x for x in bpy.context.scene.objects if x.type == "ARMATURE"), None)
    if ao is None:
        print("anim_shots: 场景里没有骨架", file=sys.stderr)
        raise SystemExit(2)
    ao.animation_data_create()

    sc = bpy.context.scene
    cd = bpy.data.cameras.new("C")
    cam = bpy.data.objects.new("C", cd)
    sc.collection.objects.link(cam)
    cd.type = "ORTHO"
    cd.ortho_scale = 1.05
    sc.camera = cam
    if view == "side":
        cam.location = mathutils.Vector((0, 2.4, 0.52))
        cam.rotation_euler = (math.radians(90), 0, math.radians(180))
    else:
        cam.location = mathutils.Vector((2.4, 0, 0.52))
        cam.rotation_euler = (math.radians(90), 0, math.radians(90))
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "STUDIO"
    sh.color_type = "SINGLE"
    sh.single_color = (0.72, 0.74, 0.78)
    sh.show_shadows = False
    sh.show_cavity = True
    sh.cavity_type = "BOTH"
    sc.render.resolution_x, sc.render.resolution_y = 420, 700
    sc.world = bpy.data.worlds.new("W")
    sc.world.color = (0.96, 0.96, 0.98)

    for tr in (ao.animation_data.nla_tracks or []):
        tr.mute = True
    acts = {a.name: a for a in bpy.data.actions}
    print("ACTIONS", sorted(acts))

    out = []
    for grp in spec.split(" "):
        name, fl = grp.split(":")
        if view == "front" and not allow_front:
            print("SIDE_REQUIRED 动作读数不接受正视（stride 沿 X 会被压平）；要出正视请显式 --allow-front")
            sys.exit(3)
        act = None
        for k in acts:
            if k.startswith(name) or name in k:
                act = acts[k]
        if act is None:
            print("MISS", name)
            continue
        ao.animation_data.action = act
        for f in [int(x) for x in fl.split(",")]:
            sc.frame_set(f)
            p = os.path.join(outdir, "%s_%02d.png" % (name, f))
            sc.render.filepath = p
            bpy.ops.render.render(write_still=True)
            out.append(p)
            print("SHOT", p)
    print("SHOTS " + " ".join(out))


if __name__ == "__main__":
    main()
