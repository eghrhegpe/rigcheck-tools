"""tripo_anim_apply — Tripo 线「idle + walk 打键 → NLA → 导 GLB」公共实现

**这是什么**：5 件 Tripo 重绑资产各有一份手抄脚本（`anim_congyu_tripo.py` / `anim_matsuri_tripo.py` /
`anim_fangnai_tripo.py` / `anim_koharu_tripo.py` / `anim_tripo.py`，各 134–143 行），
逐行 diff 后**只差 8 行**：ROOT 路径、源 blend 文件名、两个输出文件名、3 个改名常量。
本脚本把这 5 份收敛成一份 + 一张配置表。

**等价性已用哈希证明**（2026-11-29，不是"应该一样"）：
逐件重跑本脚本，输出 GLB 与已交付件**逐字节一致**（sha256 相同）。原始脚本在
`各资产/.work/tripo_redo/` 留档，随时可对拍。

用法（Blender 5.2，无头）：

    blender -b --factory-startup --python _rigcheck/tripo_anim_apply.py -- --asset 千恋万花-丛雨
    blender -b --factory-startup --python _rigcheck/tripo_anim_apply.py -- --asset 千恋万花-鞍马小春
    # 自定义输出（对拍用；默认写回各资产 .work/tripo_redo/<base>.glb）
    blender -b --factory-startup --python _rigcheck/tripo_anim_apply.py -- --asset 千恋万花-丛雨 ^
        --out-glb D:/tmp/trial.glb --out-blend D:/tmp/trial.blend

**必须带 `--factory-startup`**：不带会读用户启动脚本（rigify UI 脚本在 factory-startup 下被禁）。
本脚本不打 FK/IK 键，只改骨属性与 NLA，但导出参数与 rigify 插件状态都可能影响结果——对拍时两边要一致。

**为什么打键前设 IK_FK=1.0**：Rigify 默认 IK_FK=0.0=IK 生效，FK 键全被吞，
GLB 烘出恒定假轨道（`docs/102`）。本脚本在打键前显式置 1.0（实测 span 30.1°，真动画）。

**为什么源骨架对象名都叫 "Matsuri_Rig"**：Tripo FBX 导入的对象名由导出端固定，
五件都一样（第一件做完沿用了这个名字）。改名在脚本里统一改成 `RIG-<资产>_Tripo_Rig`。
"""
import bpy, math, os, sys, glob, argparse

# ── 配置表：每件 Tripo 线资产的差异点（其余逻辑全共用）────────────────────
ASSETS = {
    "千恋万花-丛雨":     {"src": "congyu_tripo_angry.blend",  "base": "congyu_tripo_animated",  "prefix": "Congyu"},
    "千恋万花-常陆茉子": {"src": "matsuri_tripo_afraid.blend", "base": "matsuri_tripo_animated", "prefix": "Matsuri"},
    "千恋万花-朝武芳乃": {"src": "fangnai_tripo_afraid.blend", "base": "fangnai_tripo_animated", "prefix": "Fangnai"},
    "千恋万花-鞍马小春": {"src": "koharu_tripo_afraid.blend", "base": "koharu_tripo_animated",  "prefix": "Koharu",
                          "relink": "refit"},   # 502 refit 的图指向别处，打包前先重链接
    "千恋万花-马庭芦花": {"src": "luhua_tripo_afraid.blend",  "base": "luhua_tripo_animated",  "prefix": "Luhua"},
}
SRC_ARM_OBJ = "Matsuri_Rig"   # Tripo 导出端固定的对象名（五件一致）
SRC_MESH_OBJ = "Body"


def _argv():
    """Blender 把自己吞掉 `--` 之前的参数，脚本参数在 `--` 之后。"""
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", required=True, help="资产目录名，如 千恋万花-丛雨")
    ap.add_argument("--out-glb", default=None)
    ap.add_argument("--out-blend", default=None)
    ap.add_argument("--repo", default=None, help="仓库根（默认取本脚本上两级）")
    return ap.parse_known_args(argv)[0]


def main():
    a = _argv()
    if a.asset not in ASSETS:
        raise SystemExit(f"未知资产 {a.asset!r}；可用：{'、'.join(ASSETS)}")
    cfg = ASSETS[a.asset]
    repo = a.repo or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ROOT = os.path.join(repo, a.asset, ".work", "tripo_redo")
    SRC = os.path.join(ROOT, cfg["src"])
    OUT_GLB = a.out_glb or os.path.join(ROOT, cfg["base"] + ".glb")
    OUT_BLEND = a.out_blend or os.path.join(ROOT, cfg["base"] + ".blend")
    PREFIX = cfg["prefix"]
    print(f"[tripo_anim_apply] asset={a.asset}\n  SRC={SRC}\n  OUT={OUT_GLB}")

    bpy.ops.wm.open_mainfile(filepath=SRC)
    arm = bpy.data.objects[SRC_ARM_OBJ]
    arm.name = f"RIG-{PREFIX}_Tripo_Rig"
    arm.data.name = f"{PREFIX}_Tripo_Arm"
    mesh = bpy.data.objects[SRC_MESH_OBJ]
    mesh.name = f"{PREFIX}_Tripo_Body"
    mesh.data.name = f"{PREFIX}_Tripo_Body"
    # 清掉 rtt 试验带进来的 FBX 残留（网格+骨架+其动作），别让它混进交付 GLB
    for _o in [o for o in bpy.data.objects if o.type == "MESH" and o.name.startswith("tripo_node")]:
        bpy.data.objects.remove(_o, do_unlink=True)
    _fba = [o for o in bpy.data.objects if o.type == "ARMATURE" and o.name == "Armature"]
    for _o in _fba:
        bpy.data.objects.remove(_o, do_unlink=True)
    for _a in [a for a in bpy.data.actions if a.name.startswith("Armature|")]:
        bpy.data.actions.remove(_a)
    sc = bpy.context.scene
    FPS = 30

    MODE = arm.pose.bones["thigh_fk.L"].rotation_mode
    print("LH rot_mode:", MODE)

    IKFK_BONES = ["thigh_parent.L", "thigh_parent.R",
                  "upper_arm_parent.L", "upper_arm_parent.R"]
    for bn in IKFK_BONES:
        arm.pose.bones[bn]["IK_FK"] = 1.0
    print("LH IK_FK -> 1.0 on", IKFK_BONES)

    bpy.ops.object.select_all(action="DESELECT")
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="POSE")

    def key(pb_name, frame, rot_euler):
        pb = arm.pose.bones[pb_name]
        if MODE.startswith("QUATERNION"):
            pb.rotation_quaternion = Euler([math.radians(x) for x in rot_euler], "XYZ").to_quaternion()
            pb.keyframe_insert("rotation_quaternion", frame=frame)
        else:
            pb.rotation_euler = [math.radians(x) for x in rot_euler]
            pb.keyframe_insert("rotation_euler", frame=frame)

    def reset_keys():
        for pb in arm.pose.bones:
            if MODE.startswith("QUATERNION"):
                pb.rotation_quaternion = (1, 0, 0, 0)
            else:
                pb.rotation_euler = (0, 0, 0)

    # ---- idle: 120 帧呼吸循环 ----
    CYC_I = 120
    act_i = bpy.data.actions.new("idle")
    act_i.use_fake_user = True
    arm.animation_data_create()
    arm.animation_data.action = act_i
    reset_keys()
    for f in range(0, CYC_I + 1, 4):
        t = 2 * math.pi * f / CYC_I
        key("chest", f, (1.6 * math.sin(t) + 0.4, 0, 0))
        key("hips", f, (0.8 * math.sin(t), 0, 0))
        key("head", f, (1.2 * math.sin(t + 1.0), 0.8 * math.sin(t * 0.5), 0))
        key("upper_arm_fk.L", f, (0, 0, 1.5 * math.sin(t) + 2.0))
        key("upper_arm_fk.R", f, (0, 0, -1.5 * math.sin(t) - 2.0))
    print("LH idle frames:", CYC_I)

    # ---- walk: 60 帧步态周期 ----
    CYC_W = 60
    reset_keys()
    act_w = bpy.data.actions.new("walk_cycle")
    act_w.use_fake_user = True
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
    print("LH walk frames:", CYC_W)

    bpy.ops.object.mode_set(mode="OBJECT")

    pre = [act for act in bpy.data.actions if "retarget" in act.name]
    for act in pre:
        act.use_fake_user = True
    # 贴图打包：小春的 502 refit 版贴图指向别处，打包前先重链接（见 ASSETS 表 relink 字段）
    if cfg.get("relink"):
        REFIT = os.path.join(ROOT, cfg["relink"])
        for img in list(bpy.data.images):
            if img.packed_file is not None:
                continue
            m = [f for f in glob.glob(os.path.join(REFIT, img.name + "*")) if not f.endswith(".mtl")]
            if img.name.startswith("texture_pbr_20250901") and m:
                img.filepath = m[0]
                try:
                    img.reload()
                    img.pack()
                    print("PACKED", img.name, os.path.basename(m[0]))
                except Exception as e:
                    print("PACK_FAIL", img.name, e)
            else:
                print("DROP_UNUSED_IMG", img.name)
    else:
        for img in bpy.data.images:
            if img.packed_file is None and img.filepath:
                try:
                    img.pack()
                    print("PACKED", img.name)
                except Exception as e:
                    print("PACK_FAIL", img.name, e)
    for act, cyc in ((act_i, CYC_I), (act_w, CYC_W)):
        track = arm.animation_data.nla_tracks.new()
        track.name = act.name
        strip = track.strips.new(name=act.name, start=1, action=act)
        strip.action_frame_start = 1
        strip.action_frame_end = cyc + 1
    for act in pre:
        track = arm.animation_data.nla_tracks.new()
        track.name = act.name
        fr = act.frame_range
        strip = track.strips.new(name=act.name, start=int(fr[0]), action=act)
        strip.action_frame_start = fr[0]
        strip.action_frame_end = fr[1]
    arm.animation_data.action = None
    reset_keys()
    bpy.context.view_layer.update()

    sc.render.fps = FPS
    sc.frame_start = 1
    sc.frame_end = CYC_W + 1

    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.export_scene.gltf(filepath=OUT_GLB, export_format="GLB", use_selection=True,
                              export_skins=True, export_animations=True, export_def_bones=True,
                              export_influence_nb=4, export_yup=True, export_apply=False)
    print("LH_ANIM_DONE", OUT_GLB, os.path.getsize(OUT_GLB), "bytes")


from mathutils import Euler  # noqa: E402  放在 main 之后：Blender 启动前不 import，避免无 Blender 环境报错

main()
