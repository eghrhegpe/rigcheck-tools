"""rtt_tripo.py — Tripo 41 骨 FBX 库存动画 → 自家骨架重定向（docs/115，芦花试点泛化）

用法：
  blender -b 资产.blend --python _rigcheck/rtt_tripo.py -- <fbx> <out_blend> <map.json>

map.json: {"src_bone": "tgt_bone", ...}；缺省表 UE→Rigify 7 段脊柱版。
骨架自动挑法：取「映射目标骨命中最多」的既有骨架（避开 blend 里的 metarig 与导入的 FBX 骨架）。
方法与坑见 docs/115：本地增量转移（纯旋转），先挂 action 再 keyframe_insert。
"""
import json
import sys
from pathlib import Path

import bpy

ARGS = sys.argv[sys.argv.index("--") + 1:]
FBX, OUT, MAPJ = ARGS[0], ARGS[1], ARGS[2]

MAP = json.load(open(MAPJ, encoding="utf-8"))


def main():
    arm_names = {o.name for o in bpy.data.objects}
    before_act = set(bpy.data.actions)
    bpy.ops.import_scene.fbx(filepath=FBX)
    src = next(o for o in bpy.data.objects
               if o.type == "ARMATURE" and o.name not in arm_names)
    ad = src.animation_data

    # 骨架挑选：既有骨架里映射目标命中最多者（metarig 命中 0）
    tgt, best = None, -1
    for o in bpy.data.objects:
        if o.type != "ARMATURE" or o.name not in arm_names:
            continue
        hit = sum(1 for t in MAP.values() if t in o.pose.bones)
        print("CAND", o.name, "hit", hit)
        if hit > best:
            tgt, best = o, hit
    assert best > 0, "没有任何骨架命中映射目标"
    print("TGT", tgt.name, len(tgt.data.bones), "bones  hit", best)

    tgt.animation_data.action = None  # 多动作循环里逐条挂, 见下
    for t in list(tgt.animation_data.nla_tracks):
        t.mute = True
    for pb in tgt.pose.bones:
        pb.rotation_mode = "QUATERNION"

    import mathutils
    pairs = []
    for sn, tn in MAP.items():
        spb, tpb = src.pose.bones.get(sn), tgt.pose.bones.get(tn)
        if spb and tpb:
            pairs.append((spb, tpb))
        else:
            print("MISS", sn, "->", tn)

    # 全部新 action 逐条重定向 (docs/117 坑 2: use_fake_user 防孤儿; 坑 1: 先挂架再插键)
    src_acts = [a for a in bpy.data.actions if a not in before_act]
    for a in src_acts:
        ad.action = a  # 源骨架逐帧驱动靠它, 多动作要逐条重挂
        f0, f1 = (int(round(x)) for x in a.frame_range)
        print("SRC", src.name, len(src.data.bones), "bones  ACT", a.name, (f0, f1))
        new_name = f"{Path(a.name).stem}_retarget"  # 按源名命名, 不再硬编码两条
        act = bpy.data.actions.new(new_name)
        act.use_fake_user = True
        tgt.animation_data.action = act  # 先挂架再插键
        slots = list(act.slots)
        for f in range(f0, f1 + 1):
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()
            for spb, tpb in pairs:
                rs = spb.bone.matrix_local.to_3x3().to_quaternion()
                ls = mathutils.Matrix.LocRotScale(
                    spb.location, spb.rotation_quaternion, spb.scale).to_3x3().to_quaternion()
                d = ls @ rs.inverted()
                rt = tpb.bone.matrix_local.to_3x3().to_quaternion()
                tpb.rotation_quaternion = d @ rt
                tpb.keyframe_insert("rotation_quaternion", frame=f)
        tgt.animation_data.action = None
        print("RTT", new_name, "pairs", len(pairs))

    for t in list(tgt.animation_data.nla_tracks):
        t.mute = False

    bpy.ops.wm.save_as_mainfile(filepath=OUT)
    print("SAVED", OUT, "frames", f0, f1, "pairs", len(pairs))


main()
