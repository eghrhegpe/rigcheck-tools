# -*- coding: utf-8 -*-
"""redo_idlewalk.py — 同构链 idle/walk 打键公共版（docs/120 第 4 步）

各资产 .work/tripo_redo/anim_*_tripo.py 的公共收敛（5 份 134 行只差 6 行常量）：
stageB 产物 blend（带 NLA 的 rtt 重定向动作）→ 打键前 IK_FK=1.0 →
idle（120 帧呼吸）+ walk_cycle（60 帧步态）两 action → NLA 叠放 → 导出 GLB。

纪律（docs/102，全部实测过）：
  - **打键前先设 IK_FK=1.0**（thigh_parent/upper_arm_parent L/R），
    否则 Rigify IK 吞 FK 键 → GLB 动画轨道 span 1~2° 假动画；
  - 验收成对读：anim_probe 最坏 mm + GLB 轨道 span（`glb_anim_peek`）。

跑法：
  blender -b --factory-startup --python _rigcheck/redo_idlewalk.py -- \
      <stageB件.blend> <out_glb> <out_blend> [--arm 骨架名] [--mesh 网格名] \
      [--tex-dir refit贴图目录] [--clean-fbx]
  --clean-fbx：删 rtt 试验带进来的 FBX 残留（tripo_node* 网格 / 名为 Armature 的骨架 / Armature| 动作），
               防它混进交付 GLB（116 坑「交付前必查 meshes=1」）。
  --tex-dir D：未 pack 的贴图按 图名* 在 D 里找回路（小春 502 refit 特例，默认不开）。
"""
import sys, os, math, bpy
from mathutils import Euler

W = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT_GLB, OUT_BLEND = W[0], W[1], W[2]
rest = W[3:]
def opt(flag, default):
    return rest[rest.index(flag) + 1] if flag in rest else default
ARM = opt("--arm", "Matsuri_Rig")
MESH = opt("--mesh", "Body")
TEXDIR = opt("--tex-dir", None)
CLEAN_FBX = "--clean-fbx" in rest

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = bpy.data.objects[ARM]
mesh = bpy.data.objects[MESH]

if CLEAN_FBX:
    for _o in [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("tripo_node")]:
        bpy.data.objects.remove(_o, do_unlink=True)
    for _o in [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Armature"]:
        bpy.data.objects.remove(_o, do_unlink=True)
    for _a in [a for a in bpy.data.actions if a.name.startswith("Armature|")]:
        bpy.data.actions.remove(_a)
    print("CLEAN|fbx 残留已清")

# ---- 打键前 IK_FK=1.0（102 铁律）----
IKFK_BONES = ["thigh_parent.L", "thigh_parent.R", "upper_arm_parent.L", "upper_arm_parent.R"]
set_ikfk = 0
for bn in IKFK_BONES:
    pb = arm.pose.bones.get(bn)
    if pb:
        pb["IK_FK"] = 1.0; set_ikfk += 1
print("IKFK|->1.0 on %d bones" % set_ikfk)

FPS = 30
MODE = arm.pose.bones["thigh_fk.L"].rotation_mode

bpy.ops.object.select_all(action="DESELECT")
arm.select_set(True); bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="POSE")

def key(pb_name, frame, rot_euler):
    pb = arm.pose.bones[pb_name]
    if MODE.startswith("QUATERNION"):
        pb.rotation_quaternion = Euler([math.radians(a) for a in rot_euler], "XYZ").to_quaternion()
        pb.keyframe_insert("rotation_quaternion", frame=frame)
    else:
        pb.rotation_euler = [math.radians(a) for a in rot_euler]
        pb.keyframe_insert("rotation_euler", frame=frame)

def reset_keys():
    for pb in arm.pose.bones:
        if MODE.startswith("QUATERNION"):
            pb.rotation_quaternion = (1, 0, 0, 0)
        else:
            pb.rotation_euler = (0, 0, 0)

# ---- idle: 120 帧呼吸循环 ----
CYC_I = 120
act_i = bpy.data.actions.new("idle"); act_i.use_fake_user = True
arm.animation_data_create(); arm.animation_data.action = act_i
reset_keys()
for f in range(0, CYC_I + 1, 4):
    t = 2 * math.pi * f / CYC_I
    key("chest", f, (1.6 * math.sin(t) + 0.4, 0, 0))
    key("hips", f, (0.8 * math.sin(t), 0, 0))
    key("head", f, (1.2 * math.sin(t + 1.0), 0.8 * math.sin(t * 0.5), 0))
    key("upper_arm_fk.L", f, (0, 0, 1.5 * math.sin(t) + 2.0))
    key("upper_arm_fk.R", f, (0, 0, -1.5 * math.sin(t) - 2.0))
print("IDLE|frames:", CYC_I)

# ---- walk: 60 帧步态周期 ----
CYC_W = 60
reset_keys()
act_w = bpy.data.actions.new("walk_cycle"); act_w.use_fake_user = True
arm.animation_data.action = act_w
for i in range(CYC_W + 1):
    t = 2 * math.pi * i / CYC_W
    lt, rt = 30 * math.sin(t), 30 * math.sin(t + math.pi)
    lk = max(0.0, 50 * math.sin(t + math.pi * 0.5) * 0.5) if math.sin(t + math.pi * 0.5) > 0 else 0.0
    rk = max(0.0, 50 * math.sin(t + math.pi * 1.5) * 0.5) if math.sin(t + math.pi * 1.5) > 0 else 0.0
    la, ra = -20 * math.sin(t), 20 * math.sin(t)
    key("thigh_fk.L", i, (-lt, 0, 0))
    key("thigh_fk.R", i, (-rt, 0, 0))
    key("shin_fk.L", i, (lk, 0, 0))
    key("shin_fk.R", i, (rk, 0, 0))
    key("upper_arm_fk.L", i, (la, 0, 0))
    key("upper_arm_fk.R", i, (ra, 0, 0))
    key("torso", i, (3 * math.sin(2 * t), 5, 0))
print("WALK|frames:", CYC_W)

bpy.ops.object.mode_set(mode="OBJECT")

# 已挂的 rtt 重定向动作（*retarget）先 fake_user，随后叠 NLA
pre = [a for a in bpy.data.actions if "retarget" in a.name]
for a in pre:
    a.use_fake_user = True

if TEXDIR:
    import glob
    for img in list(bpy.data.images):
        if img.packed_file is not None:
            continue
        m = [f for f in glob.glob(os.path.join(TEXDIR, img.name + "*")) if not f.endswith(".mtl")]
        if m:
            img.filepath = m[0]
            if img.source == "FILE":
                img.reload()
    print("TEXDIR|%s 路径已修" % TEXDIR)
for img in bpy.data.images:
    if img.packed_file is None and img.filepath:
        try:
            img.pack()
        except Exception as e:
            print("PACK_FAIL", img.name, e)

for act, cyc in ((act_i, CYC_I), (act_w, CYC_W)):
    track = arm.animation_data.nla_tracks.new()
    track.name = act.name
    strip = track.strips.new(name=act.name, start=1, action=act)
    strip.action_frame_start = 1
    strip.action_frame_end = cyc + 1
for a in pre:
    track = arm.animation_data.nla_tracks.new()
    track.name = a.name
    fr = a.frame_range
    strip = track.strips.new(name=a.name, start=int(fr[0]), action=a)
    strip.action_frame_start = fr[0]
    strip.action_frame_end = fr[1]
arm.animation_data.action = None
reset_keys()
bpy.context.view_layer.update()

sc = bpy.context.scene
sc.render.fps = FPS
sc.frame_start = 1
sc.frame_end = CYC_W + 1

bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
bpy.ops.object.select_all(action="DESELECT")
mesh.select_set(True); arm.select_set(True)
bpy.context.view_layer.objects.active = arm
bpy.ops.export_scene.gltf(filepath=OUT_GLB, export_format="GLB", use_selection=True,
    export_skins=True, export_animations=True, export_def_bones=True,
    export_influence_nb=4, export_yup=True, export_apply=False)
print("DONE|", OUT_GLB, os.path.getsize(OUT_GLB), "bytes")
