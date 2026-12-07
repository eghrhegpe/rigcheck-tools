"""姿态取证出图（只读 blend，产出 PNG）：闸门读数说「手插进头发 42.88mm」，图能不能对上。

为什么要有：G6/G7 的数字全是顶点/边层面的统计，没人看见过它长什么样。
这个脚本按指定骨与角度摆姿势，把 头发 染红、手/臂 染蓝、其余灰，正面正交相机出全身 + 胯部特写。

用法：blender -b <blend> -P pose_proof.py -- --out <目录> [--poses rest,L-60,L+60] \
        [--res 720x960] [--crop-z 0.50 --crop-h 0.34]
"""
import bpy, sys, os
import numpy as np

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import pose_util  # noqa: E402  （静音约束：不然底姿被 COPY_TRANSFORMS 盖回 rest，出的是假图）

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def g(n, d):
    return argv[argv.index(n) + 1] if n in argv else d


OUT = g("--out", "/tmp/proof")
POSES = [x for x in g("--poses", "rest,upper_arm.L:-60,upper_arm.L:+60").split(",") if x]
RES = g("--res", "720x960")
CROP_Z = float(g("--crop-z", "0.50"))
CROP_H = float(g("--crop-h", "0.34"))
os.makedirs(OUT, exist_ok=True)

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda x: sum(len(m.data.vertices) for m in bpy.data.objects
                            if m.type == "MESH" and any(mm.type == "ARMATURE" and mm.object is x
                                                        for mm in m.modifiers)))
meshes = [o for o in bpy.data.objects if o.type == "MESH"
          and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)]


def tint(o, rgb):
    o.color = (rgb[0], rgb[1], rgb[2], 1.0)


for o in meshes:
    nm = o.name.lower()
    if "hair" in nm:
        tint(o, (0.85, 0.10, 0.10))
    elif nm.startswith(("hand", "arm", "palm", "thumb")):
        tint(o, (0.10, 0.35, 0.95))
    else:
        tint(o, (0.72, 0.72, 0.72))

scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light = "STUDIO"
sh.color_type = "OBJECT"
sh.show_object_outline = True
rw, rh = (int(x) for x in RES.lower().split("x"))
scene.render.resolution_x, scene.render.resolution_y = rw, rh
scene.render.film_transparent = False
scene.world = bpy.data.worlds.new("proofw") if not scene.world else scene.world
scene.world.color = (0.94, 0.94, 0.94)

# 正交相机：从 +Y 看（本线正面 = +Y）
cam_data = bpy.data.cameras.new("proofcam")
cam_data.type = "ORTHO"
cam = bpy.data.objects.new("proofcam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
cam.rotation_euler = (1.5707963, 0.0, 3.14159265)   # 朝 -Y

def height():
    zs = []
    for o in meshes:
        mw = o.matrix_world
        step = max(1, len(o.data.vertices) // 400)
        zs += [(mw @ o.data.vertices[i].co).z for i in range(0, len(o.data.vertices), step)]
    return min(zs), max(zs)

z0, z1 = height()


def frame(zc, span):
    cam_data.ortho_scale = span
    cam.location = (0.0, 3.0, zc)
    scene.render.resolution_x = rw if span > 0.6 else int(rw * 0.8)
    scene.render.resolution_y = rh if span > 0.6 else int(rh * 0.8)


def clear_pose():
    for b in arm.pose.bones:
        b.rotation_mode = "XYZ"
        b.rotation_euler = (0.0, 0.0, 0.0)
        b.location = (0.0, 0.0, 0.0)


def pose(bone, deg):
    clear_pose()
    pose_util.unmute_all()
    for ob in bpy.data.objects:
        if ob.type == "ARMATURE":
            pose_util.mute(ob)
    pb = arm.pose.bones.get("DEF-" + bone)
    if pb is None:
        print("NO_BONE", bone)
        return
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (np.radians(deg), 0.0, 0.0)
    bpy.context.view_layer.update()


for st in POSES:
    if st == "rest":
        clear_pose()
        pose_util.unmute_all()
        tag = "rest"
    else:
        bone, deg = st.rsplit(":", 1)
        pose(bone, float(deg))
        pb = arm.pose.bones.get("DEF-" + bone)
        if pb is not None:
            pose_util.mute(pb)
        tag = bone.replace("DEF-", "") + ("%+d" % float(deg))
    bpy.context.view_layer.update()
    for name, zc, span in (("full", (z0 + z1) / 2, (z1 - z0) * 1.06),
                           ("hip", CROP_Z, CROP_H)):
        frame(zc, span)
        scene.render.filepath = os.path.join(OUT, f"{tag}_{name}.png")
        bpy.ops.render.render(write_still=True)
        print("SHOT", scene.render.filepath)
clear_pose()
