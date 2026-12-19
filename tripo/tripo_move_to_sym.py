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
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, os, sys, argparse

from riglib import export_glb, nla_add  # noqa: E402  （导出参数/NLA 挂轨唯一实现）
import riglib  # noqa: E402  （argv_after_dashdash 走模块名调用：from import 不绑 riglib）
from tripo.tripo_pipeline import cfg as _cfg  # noqa: E402  （每件差异点住在 configs/tripo_pipeline.json，docs/1015）

# 动作帧长（用于 frame_end = max + 1；与原始脚本的 CYC 表一致）
CYC = {"idle": 120, "walk_cycle": 60, "afraid_retarget": 63, "angry_01_retarget": 85}


def _argv():
    argv = riglib.argv_after_dashdash()
    ap = argparse.ArgumentParser()
    ap.add_argument("--asset", required=True)
    ap.add_argument("--out-glb", default=None)
    ap.add_argument("--out-blend", default=None)
    ap.add_argument("--repo", default=None)
    return ap.parse_known_args(argv)[0]


def main():
    a = _argv()
    cfg = _cfg(a.asset, "sym")   # 不认识的资产在数据层就报错（列出可用件）
    repo = a.repo or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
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
        fr = act.frame_range  # R16 收敛时这行随循环一起被删了，print 还在读 → NameError
        nla_add(rig, act)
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
    export_glb(OUT_GLB)
    print("[move] GLB", OUT_GLB, os.path.getsize(OUT_GLB), "bytes")
    print("MOVE_DONE")


if __name__ == "__main__":
    main()
