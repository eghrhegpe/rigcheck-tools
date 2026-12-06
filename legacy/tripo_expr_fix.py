"""tripo_expr_fix.py — 修 sym 交付件表情动画真空（docs/126）

**问题**：四件 sym 交付件的表情动作（afraid/angry）在 GLB 里是空的——
曲线写到了 Rigify 的 DEF-* 骨，被 COPY_TRANSFORMS（influence=1.0，拉 tweak 链）整帧覆盖。
anim_probe 读到的 0.00mm 不是假数，是交付现实。idle/walk 正常（走 FK 控制骨，不被覆盖）。

**修法**：把表情曲线从 DEF 骨搬到 COPY_TRANSFORMS subtarget 控制骨。
DEF 曲线本身编码了正确动作，只是被约束压死；搬到 subtarget 后经同一约束正常驱动 DEF 骨。
原地转移，不依赖外部源 FBX（多已不在盘）。

**验证**（芳乃 trial，docs/126 §修法已验证成功）：
- blend 层：afraid 0.00 → 61.70mm（gate 9mm，1152 边 >gate）
- GLB 层：afraid 0.00 → 59.24mm（1458 边 >gate）；idle 1.40 / walk 3.46mm（正常）

用法（Blender 5.2，无头）：

    blender -b <sym blend> --python _rigcheck/tripo_expr_fix.py -- --expr <表情动作名> [--out-glb P] [--dry]

对每根表情曲线：按 COPY_TRANSFORMS 约束检测驱动链（不硬编码骨名，符合「检测优于硬编码」纪律），
搬到 subtarget 控制骨。原 DEF 曲线备份到 <exprfix dir>/_def_curve_snapshot.json（防回滚）。
"""
import bpy, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import pick_armature  # noqa: E402


def _argv():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    kv = {}
    for i in range(0, len(a) - 1, 2):
        kv[a[i].lstrip("-")] = a[i + 1]
    return kv


def _bones_in_action(act):
    """表情动作里被动画的骨集合（读 fcurve data_path）。"""
    s = set()
    for layer in getattr(act, "layers", []):
        for strip in layer.strips:
            for cb in getattr(strip, "channelbags", []):
                for fc in cb.fcurves:
                    dp = fc.data_path
                    if 'pose.bones["' in dp:
                        s.add(dp.split('pose.bones["')[1].split('"]')[0])
    return s


def main():
    o = _argv()
    expr_name = o.get("expr")
    dry = "dry" in o
    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2

    # 定位表情动作（*_retarget 且非 idle/walk）
    expr_act = None
    if expr_name:
        expr_act = bpy.data.actions.get(expr_name)
        if expr_act is None:
            print(f"EXPR_NOT_FOUND {expr_name!r}")
            return 2
    else:
        # 默认：名字以 _retarget 结尾且不是 idle/walk
        cands = [a for a in bpy.data.actions
                 if a.name.endswith("_retarget") and a.name not in ("idle", "walk_cycle")]
        if len(cands) != 1:
            print(f"EXPR_AMBIGUOUS {[a.name for a in cands]}；用 --expr <名> 指定")
            return 2
        expr_act = cands[0]
    print(f"[expr_fix] expr action={expr_act.name}")

    # DEF 骨 → COPY_TRANSFORMS subtarget 映射（检测，不硬编码）
    def_to_ctrl = {}
    no_ct = []
    for db in _bones_in_action(expr_act):
        dpb = arm.pose.bones[db]
        cts = [c.subtarget for c in dpb.constraints if c.type == "COPY_TRANSFORMS"]
        if cts:
            def_to_ctrl[db] = cts[0]
        else:
            no_ct.append(db)
    total = len(def_to_ctrl) + len(no_ct)
    print(f"[expr_fix] DEF bones={total}  has_CT={len(def_to_ctrl)}  no_CT(保留原位)={len(no_ct)}")

    # 备份原 DEF 曲线（防回滚）
    work = os.path.dirname(bpy.data.filepath) or os.getcwd()
    snap_path = os.path.join(work, "_def_curve_snapshot.json")
    snap = {"def_to_ctrl": def_to_ctrl, "no_ct": no_ct, "def_curves": []}
    for layer in getattr(expr_act, "layers", []):
        for strip in layer.strips:
            for cb in getattr(strip, "channelbags", []):
                for fc in cb.fcurves:
                    dp = fc.data_path
                    if 'pose.bones["' not in dp:
                        continue
                    bone = dp.split('pose.bones["')[1].split('"]')[0]
                    if bone in def_to_ctrl:
                        snap["def_curves"].append({
                            "layer": layer.name, "strip": strip.name,
                            "dp": dp, "ai": fc.array_index,
                            "kps": [(k.co[0], k.co[1]) for k in fc.keyframe_points],
                            "ext": fc.extrapolation,
                        })
    with open(snap_path, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    print(f"[expr_fix] 备份 {len(snap['def_curves'])} 条 DEF 曲线 → {snap_path}")

    if dry:
        print("DRY_DONE")
        return 0

    # 搬运：DEF → subtarget 曲线（先建新、再删旧）
    moved = 0
    for layer in getattr(expr_act, "layers", []):
        for strip in layer.strips:
            for cb in getattr(strip, "channelbags", []):
                to_add = []
                for fc in list(cb.fcurves):
                    dp = fc.data_path
                    if 'pose.bones["' not in dp:
                        continue
                    bone = dp.split('pose.bones["')[1].split('"]')[0]
                    if bone not in def_to_ctrl:
                        continue
                    ch = dp.split('"].')[-1]
                    new_dp = f'pose.bones["{def_to_ctrl[bone]}"].{ch}'
                    to_add.append((new_dp, fc.array_index,
                                   [(k.co[0], k.co[1]) for k in fc.keyframe_points],
                                   fc.extrapolation))
                    cb.fcurves.remove(fc)
                for dp, ai, kps, ext in to_add:
                    nfc = cb.fcurves.new(dp, index=ai)
                    nfc.extrapolation = ext
                    nkp = nfc.keyframe_points
                    nkp.add(len(kps))
                    for kp, (f, v) in zip(nkp, kps):
                        kp.co = (f, v)
                        kp.interpolation = 'BEZIER'
                    moved += 1
    print(f"[expr_fix] moved {moved} fcurves DEF->subtarget")

    out_glb = o.get("out-glb")
    if out_glb:
        # 导出 GLB（rig + deform mesh，排除 WGT-*）
        rig_meshes = [ob for ob in bpy.data.objects
                      if ob.type == "MESH"
                      and any(m.type == "ARMATURE" and m.object == arm for m in ob.modifiers)]
        bpy.ops.object.select_all(action="DESELECT")
        for ob in [arm] + rig_meshes:
            ob.select_set(True)
        bpy.context.view_layer.objects.active = arm
        bpy.ops.export_scene.gltf(
            filepath=out_glb, export_format="GLB", use_selection=True,
            export_skins=True, export_animations=True, export_def_bones=True,
            export_influence_nb=4, export_yup=True, export_apply=False,
        )
        print(f"[expr_fix] GLB {out_glb} {os.path.getsize(out_glb)} bytes")

    bpy.ops.wm.save_mainfile()
    print("EXPR_FIX_DONE")
    return 0


if __name__ == "__main__":
    sys.exit(main())
