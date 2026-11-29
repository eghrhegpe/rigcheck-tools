"""check_bind.py — 检查 .blend 里 mesh 与 armature 的真实绑定关系

    blender -b asset.blend --python check_bind.py

只回答问题：这个网格到底会不会跟着骨架动？
权重存在 ≠ 绑定成立。缺 Armature 修改器 / 修改器指向别的骨架 / 顶点组名对不上骨名，
都会导出成 skins:0 的 GLB（引擎里就是静态模型）。
"""
import sys

import bpy


def mod_label(m):
    tgt = getattr(m, "object", None)
    return f"{m.type}→{tgt.name}" if tgt is not None else m.type


def main():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    print(f"ARMATURES {len(arms)}: " + ", ".join(a.name for a in arms))
    bad = 0
    for ob in [o for o in bpy.data.objects if o.type == "MESH"]:
        arm_mods = [m for m in ob.modifiers if m.type == "ARMATURE"]
        vg = [g.name for g in ob.vertex_groups]
        deform = 0
        wsum = 0.0
        extra = []
        for v in ob.data.vertices:
            hit = 0.0
            for g in v.groups:
                if g.weight > 1e-6:
                    hit += g.weight
            if hit > 1e-6:
                deform += 1
                wsum += hit
        status = "OK"
        if not vg and not arm_mods and arms:
            # 场景道具（地面、背景板）不是绑定对象：没有顶点组也没有骨架修改器，
            # 硬判成「权重为空」会让带环境的交付件全变 BLOCKED
            status = "SKIP_NON_RIG"
        elif not vg:
            status = "NO_VGROUPS"
        elif not arm_mods:
            status = "NO_ARMATURE_MODIFIER"
        elif any(m.object is None for m in arm_mods):
            status = "MODIFIER_TARGET_MISSING"
        else:
            mod_arm = arm_mods[0].object
            bone_names = {b.name for b in mod_arm.data.bones}
            matched = [n for n in vg if n in bone_names]
            if not matched:
                status = "VGROUP_NAMES_NOT_BONES"
            else:
                status = f"OK:{len(matched)}/{len(vg)} groups→bones"
        # 非骨架修改器只对「真正绑定的网格」有意义：Rigify 的 WGT-* 视口控件网格
        # 自带 SUBSURF 且永不进 GLB，报出来是假警报（茉子 v4 deliver 实测）。
        if status.startswith("OK"):
            for m in ob.modifiers:
                if m.type == "ARMATURE":
                    continue
                extra.append(m.type)
        if not (status.startswith("OK") or status.startswith("SKIP")):
            bad += 1
        mods = ",".join(mod_label(m) for m in ob.modifiers) or "-"
        print(f"  {ob.name:<24} verts={len(ob.data.vertices):>7} vgroups={len(vg):>3} "
              f"weighted={deform:>7} wsum={wsum:>10.1f} mods={mods}  {status}"
              + (f"  +extra:{'/'.join(extra)}" if extra else ""))
    print(f"UNBOUND_MESHES {bad}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
