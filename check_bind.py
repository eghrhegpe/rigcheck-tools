"""check_bind.py — 检查 .blend 里 mesh 与 armature 的真实绑定关系

    blender -b asset.blend --python check_bind.py [-- --out bind.json]

只回答问题：这个网格到底会不会跟着骨架动？
权重存在 ≠ 绑定成立。缺 Armature 修改器 / 修改器指向别的骨架 / 顶点组名对不上骨名，
都会导出成 skins:0 的 GLB（引擎里就是静态模型）。

R8-F2：`--out` 给出一份机器可读报告（{"records": [...]}），供 run.py 直接读。
人读文本照旧打印，但**不再是判据通道**——run.py deliver 拿不到 JSON 就按无读数退出（R31-F1）。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
import json
import sys

import bpy


def parse_argv(argv):
    """只认 --out PATH。"""
    out = None
    i = 0
    while i < len(argv):
        if argv[i] == "--out" and i + 1 < len(argv):
            out = argv[i + 1]
            i += 2
        else:
            i += 1
    return out


def mod_label(m):
    tgt = getattr(m, "object", None)
    return f"{m.type}→{tgt.name}" if tgt is not None else m.type


def main(argv=None):
    if argv is None:
        argv = _argv()
    out_path = parse_argv(argv)

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    print(f"ARMATURES {len(arms)}: " + ", ".join(a.name for a in arms))
    bad = 0
    recs = []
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
        recs.append({
            "mesh": ob.name,
            "verts": len(ob.data.vertices),
            "vgroups": len(vg),
            "weighted": deform,
            "wsum": round(wsum, 3),
            "mods": mods,
            "status": status,
            "extra": extra,
        })
    print(f"UNBOUND_MESHES {bad}")
    if out_path:
        try:
            with open(out_path, "w", encoding="utf-8") as f:
                json.dump({"records": recs, "unbound": bad}, f, ensure_ascii=False, indent=1)
                f.write("\n")
            print(f"BIND_JSON → {out_path}")
        except OSError as e:
            print(f"BIND_JSON_FAILED {e}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())