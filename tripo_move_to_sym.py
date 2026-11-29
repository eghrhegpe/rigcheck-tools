"""tripo_move_to_sym — 把 Tripo 线的动作搬到「对称骨架」上再导 GLB（公共实现）

**这是什么**：4 件 Tripo 重绑资产各有一份手抄的 `move_anim_to_sym.py`（56–68 行），
逐行 diff 后差异全部是配置级：源/输出路径、旧 blend 存放位置、动作名清单、
新骨架名的匹配子串、帧尾计算方式。本脚本把这 4 份收敛成一份 + 一张配置表。

**为什么能直接搬不用 retarget**：两版 DEF 骨名完全一致（73 个，0 差异），
所以 action 可以直接复用——这是 `116`/`117` 线的前提。

**等价性已用哈希证明**（2026-11-29）：逐件重跑本脚本，输出 GLB 与已交付件**逐字节一致**。
原始手抄脚本留在各资产 `.work/tripo_redo/`（改前已归档到同目录 `_orig/`）。

用法（Blender 5.2，无头）：

    blender -b --factory-startup --python _rigcheck/tripo_move_to_sym.py -- --asset 千恋万花-丛雨
    # 对拍用（输出到别处，不覆盖已交付件）：
    blender -b --factory-startup --python _rigcheck/tripo_move_to_sym.py -- --asset 千恋万花-丛雨 ^
        --out-glb D:/tmp/trial.glb --out-blend D:/tmp/trial.blend

**前置件**（不在本脚本职责内）：`stageB_sym.blend`（对称骨架）与旧动作 blend
（`*_tripo_animated.blend`）必须已存在——它们由 `tripo_anim_apply.py` 与
`tripo_stageb` 链产出。
"""
import bpy, os, sys, argparse

# ── 配置表：每件的差异点（其余逻辑全共用）──────────────────────────────
ASSETS = {
    "千恋万花-丛雨": {
        "new": ".work/tripo_redo/stageB_sym.blend",
        "old": ".work/tripo_redo/congyu_tripo_animated.blend",
        "out": "congyu_sym_animated",
        "actions": ["idle", "walk_cycle", "angry_01_retarget"],
        "rig_match": "Congyu_Rig",
    },
    "千恋万花-马庭芦花": {
        "new": ".work/tripo_redo/stageB_sym.blend",
        "old": ".work/tripo_redo/luhua_tripo_animated.blend",
        "out": "luhua_sym_animated",
        "actions": ["idle", "walk_cycle", "afraid_retarget"],
        "rig_match": "Luhua_Rig",
    },
    "千恋万花-鞍马小春": {
        "new": ".work/tripo_redo/stageB_sym.blend",
        "old": ".work/tripo_redo/koharu_tripo_animated.blend",
        "out": "koharu_sym_animated",
        "actions": ["idle", "walk_cycle", "afraid_retarget"],
        "rig_match": "Sym_Rig",
    },
    "千恋万花-朝武芳乃": {
        # 芳乃的旧 blend 落在 绑定成品/（不是 .work/tripo_redo/），且骨架名匹配串是 "Sym"
        "new": ".work/tripo_redo/stageB_sym.blend",
        "old": "绑定成品/fangnai_tripo_animated.blend",
        "out": "fangnai_sym_animated",
        "actions": ["idle", "walk_cycle", "afraid_retarget"],
        "rig_match": "Sym",
    },
}
# 动作帧长（用于 frame_end = max + 1；与原始脚本的 CYC 表一致）
CYC = {"idle": 120, "walk_cycle": 60, "afraid_retarget": 63, "angry_01_retarget": 85}


def _argv():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", required=True)
    ap.add_argument("--out-glb", default=None)
    ap.add_argument("--out-blend", default=None)
    ap.add_argument("--repo", default=None)
    return ap.parse_known_args(argv)[0]


def main():
    a = _argv()
    if a.asset not in ASSETS:
        raise SystemExit(f"未知资产 {a.asset!r}；可用：{'、'.join(ASSETS)}")
    cfg = ASSETS[a.asset]
    repo = a.repo or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    asset_root = os.path.join(repo, a.asset)
    NEW_BLEND = os.path.join(asset_root, cfg["new"])
    OLD_BLEND = os.path.join(asset_root, cfg["old"])
    work = os.path.join(asset_root, ".work", "tripo_redo")
    OUT_BLEND = a.out_blend or os.path.join(work, cfg["out"] + ".blend")
    OUT_GLB = a.out_glb or os.path.join(work, cfg["out"] + ".glb")
    ACTIONS = cfg["actions"]
    print(f"[tripo_move_to_sym] asset={a.asset}\n  NEW={NEW_BLEND}\n  OLD={OLD_BLEND}\n  OUT={OUT_GLB}")

    bpy.ops.wm.open_mainfile(filepath=NEW_BLEND)
    rig = [o for o in bpy.data.objects if o.type == "ARMATURE" and cfg["rig_match"] in o.name][0]
    print("[move] new rig:", rig.name)

    # append 旧动作（跨文件）
    for act_name in ACTIONS:
        bpy.ops.wm.append(
            filepath=os.path.join(OLD_BLEND, "Action", act_name),
            directory=os.path.join(OLD_BLEND, "Action"),
            filename=act_name,
        )
    print("[move] appended:", [act.name for act in bpy.data.actions if act.name in ACTIONS])

    # 挂 NLA
    rig.animation_data_create()
    scn = bpy.context.scene
    for act_name in ACTIONS:
        act = bpy.data.actions.get(act_name)
        if not act:
            print("[move] MISS action", act_name)
            continue
        act.use_fake_user = True
        track = rig.animation_data.nla_tracks.new()
        track.name = act_name
        fr = act.frame_range
        strip = track.strips.new(name=act_name, start=int(fr[0]), action=act)
        strip.action_frame_start = fr[0]
        strip.action_frame_end = fr[1]
        print("[move] NLA strip:", act_name, "frames", int(fr[0]), "->", int(fr[1]))

    rig.animation_data.action = None
    scn.frame_start = 1
    scn.frame_end = max(CYC.get(name, 0) for name in ACTIONS) + 1
    scn.render.fps = 30
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=OUT_BLEND)

    # 只导 rig + 它 deform 的 mesh（排除 rigify 的 WGT-* 控制网格，
    # 它们不在 ViewLayer 会报 cannot be selected）
    rig_meshes = [o for o in bpy.data.objects
                  if o.type == "MESH"
                  and any(m.type == "ARMATURE" and m.object == rig for m in o.modifiers)]
    bpy.ops.object.select_all(action="DESELECT")
    for o in [rig] + rig_meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = rig
    print("[move] exporting rig + meshes:", [o.name for o in rig_meshes])
    bpy.ops.export_scene.gltf(
        filepath=OUT_GLB, export_format="GLB", use_selection=True,
        export_skins=True, export_animations=True, export_def_bones=True,
        export_influence_nb=4, export_yup=True, export_apply=False,
    )
    print("[move] GLB", OUT_GLB, os.path.getsize(OUT_GLB), "bytes")
    print("MOVE_DONE")


main()
