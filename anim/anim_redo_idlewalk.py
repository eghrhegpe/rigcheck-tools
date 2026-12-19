# -*- coding: utf-8 -*-
"""anim_redo_idlewalk.py — 同构链 idle/walk 打键公共版（docs/120 第 4 步）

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
import sys, os, bpy
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.cli import payload as _argv  # noqa: E402
from core.anim_tracks import add_nla_tracks  # noqa: E402
from riglib import export_glb, nla_add, idlewalk_keys  # noqa: E402  （导出/挂轨/打键唯一实现）

def main():
    W = _argv()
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

    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True); bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="POSE")

    # 打键体收进 riglib（R16-F5）：idle 120 帧呼吸 + walk 60 帧步态，曲线数学与原内联版逐字同
    act_i, act_w = idlewalk_keys(arm)
    print("IDLE|frames: 120")
    print("WALK|frames: 60")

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

    add_nla_tracks(arm, ((act_i, 120), (act_w, 60)))
    for a in pre:
        nla_add(arm, a)
    arm.animation_data.action = None
    for pb in arm.pose.bones:   # 回 rest（原 reset_keys）
        pb.rotation_quaternion = (1, 0, 0, 0)
    bpy.context.view_layer.update()

    sc = bpy.context.scene
    sc.render.fps = FPS
    sc.frame_start = 1
    sc.frame_end = 60 + 1

    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True); arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    export_glb(OUT_GLB)
    print("DONE|", OUT_GLB, os.path.getsize(OUT_GLB), "bytes")


if __name__ == "__main__":
    main()
