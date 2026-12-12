"""把"脚本取了哪部分网格"直接画在网格上（Workbench 顶点色渲染）。

彩色语义：
  灰   = Body 渲染网格（计入量测）
  橙   = MASK-v1 命中（轴 = hand.head->tail，冻结口径）
  青   = MASK-v2 命中（轴 = 前臂指向、尺度 = 掌长）
  绿/黄/紫 = 最近骨（MMD 段定义）分别归 upper_arm / forearm / hand 的顶点
  洋红 = WGT-*/VIS-*/ORG-*/*Metarig* 控制件（已被排除，仅展示其存在）

用法: blender -b --factory-startup -P render_region.py -- <file.blend> <tag> <outdir>
"""
import bpy, sys, os, math
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from hand import hand_region as HR
from core.rig import mmd_segs, nearest_names
from core.geom import seg_dist

CTRL_PRE = ("WGT-", "WGT_", "VIS-", "VIS_", "ORG-", "ORG_", "RIG-", "RIG_")
C_GRAY = (0.58, 0.60, 0.63)
C_V1 = (1.00, 0.45, 0.05)
C_V2 = (0.00, 0.85, 0.95)
C_UARM = (0.15, 0.85, 0.30)
C_FARM = (0.95, 0.85, 0.10)
C_HAND = (0.65, 0.20, 0.95)
C_CTRL = (1.00, 0.05, 0.55)


def is_ctrl(o):
    n = o.name
    return n.startswith(CTRL_PRE) or "Metarig" in n or "metarig" in n


def set_colors(o, colors):
    me = o.data
    try:
        if "Col" in me.color_attributes:
            me.color_attributes.remove(me.color_attributes["Col"])
        at = me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
        if at is None or len(at.data) != len(me.vertices):
            print("RN WARN attr mismatch on %s (n=%s)" % (o.name, None if at is None else len(at.data)))
            return False
        for i in range(len(me.vertices)):
            c = colors[i] if i < len(colors) else C_GRAY
            at.data[i].color = (c[0], c[1], c[2], 1.0)
        me.color_attributes.active_color = at
        return True
    except Exception as e:
        print("RN WARN set_colors %s: %s: %s" % (o.name, type(e).__name__, e))
        return False


def main():
    argv = sys.argv[sys.argv.index("--") + 1:]
    path, tag, out = argv[0], argv[1], argv[2]
    os.makedirs(out, exist_ok=True)
    bpy.ops.wm.open_mainfile(filepath=path)
    rig = max((o for o in bpy.data.objects if o.type == "ARMATURE"), key=lambda r: len(r.data.bones))
    mw = rig.matrix_world

    body = None
    for o in bpy.data.objects:
        if o.type == "MESH" and not is_ctrl(o):
            if body is None or len(o.data.vertices) > len(body.data.vertices):
                body = o
    co = [body.matrix_world @ v.co for v in body.data.vertices]
    col = [C_GRAY] * len(co)

    # MASK v1 / v2
    hb = rig.data.bones.get("DEF-hand.L")
    nv1 = nv2 = 0
    if hb:
        h = mw @ hb.head_local
        try:
            fr1 = HR.palm_frame(co, h, mw @ hb.tail_local)
            if fr1:
                idx1 = set(HR.mask_indices(co, fr1))
                nv1 = len(idx1)
                for i in idx1:
                    col[i] = C_V1
        except Exception:
            pass
        fb = rig.data.bones.get("DEF-forearm.L")
        if fb:
            axis = h - (mw @ fb.head_local)
            mid = rig.data.bones.get("DEF-f_middle.01.L")
            L = (h - (mw @ mid.head_local)).length if mid else None
            if L:
                fr2 = HR.palm_frame_v2(co, h, axis, L)
                if fr2:
                    idx2 = HR.mask_indices(co, fr2)
                    nv2 = len(idx2)
                    for i in idx2:
                        col[i] = C_V2

    # 最近骨（MMD 段）着色
    center = mw @ hb.head_local if hb else Vector((0, 0, 1))
    segs, _ = mmd_segs(rig)
    names, _ = nearest_names(co, segs, center)
    cnt = dict(uarm=0, farm=0, hand=0)
    for i, n in enumerate(names):
        if n and ".L" not in n:
            continue
        if not n:
            continue
        if "upper_arm" in n:
            col[i] = C_UARM; cnt["uarm"] += 1
        elif "forearm" in n:
            col[i] = C_FARM; cnt["farm"] += 1
        elif "hand" in n:
            col[i] = C_HAND; cnt["hand"] += 1
    for o in bpy.data.objects:
        if o.type == "MESH":
            if is_ctrl(o):
                set_colors(o, [C_CTRL] * len(o.data.vertices))
            elif o is not body:
                set_colors(o, [C_GRAY] * len(o.data.vertices))
    set_colors(body, col)

    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "FLAT"
    sh.color_type = "VERTEX"
    sh.show_shadows = False
    sh.show_cavity = True
    sh.cavity_type = "BOTH"
    sh.show_object_outline = False
    sc.render.film_transparent = False
    if sc.world is None:
        sc.world = bpy.data.worlds.new("W")
    sc.world.use_nodes = False
    sc.world.color = (0.14, 0.14, 0.16)
    sc.render.resolution_x, sc.render.resolution_y = 900, 1350
    sc.render.image_settings.file_format = "PNG"

    # 相机
    cam_d = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cam_d)
    sc.collection.objects.link(cam)
    sc.camera = cam
    cam_d.type = "ORTHO"

    def shoot(name, loc, target, ortho):
        cam.location = Vector(loc)
        d = (Vector(target) - Vector(loc)).normalized()
        cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        cam_d.ortho_scale = ortho
        sc.render.filepath = os.path.join(out, "%s_%s.png" % (tag, name))
        bpy.ops.render.render(write_still=True)
        print("RN %s" % sc.render.filepath)

    tgt = (0, 0, 0.52)
    shoot("front", (0, 3.0, 0.52), tgt, 1.05)
    shoot("q34", (2.0, 2.1, 0.72), (0, 0, 0.5), 1.05)
    if hb:
        h = mw @ hb.head_local
        shoot("hand", (h.x + 0.30, h.y + 0.34, h.z + 0.08), (h.x, h.y, h.z), 0.34)
    print("RN STAT tag=%s body=%d nv1=%d nv2=%d uarm=%d farm=%d hand=%d"
          % (tag, len(co), nv1, nv2, cnt["uarm"], cnt["farm"], cnt["hand"]))


if __name__ == "__main__":
    main()
