"""rig_fbx_dump.py — Blender 无头导入 FBX，把「骨架/权重/动画/静止姿」四件事一次读全。

    blender -b --python _rigcheck/fbx_rig_dump.py -- <file.fbx> [--json out.json]

存在的意义：二进制 FBX 里的 `LimbNode`/`Skin`/`BindPose` 只能证明「结构存在」，
不能回答「几根骨、有没有手指、权重有没有漏、rest 是 T 还是 A」。
这些必须让 Blender 真的解析一遍才有数——不做这一步就去决定「要不要用它的绑定」，
等于拿文件头当证据。
"""
from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import bpy

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from riglib import argv_after_dashdash  # noqa: E402
from mathutils import Vector


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def bone_report(arm_obj):
    arm = arm_obj.data
    bones = []
    for b in arm.bones:
        bones.append({
            "name": b.name,
            "parent": b.parent.name if b.parent else None,
            "head": [round(v, 4) for v in b.head_local],
            "tail": [round(v, 4) for v in b.tail_local],
            "len": round(b.length, 4),
        })
    # 手指/扭曲骨识别
    low = [b["name"].lower() for b in bones]
    fingers = [n for n in low if any(k in n for k in ("finger", "thumb", "index", "middle", "ring", "pinky", "小指", "拇指"))]
    twists = [n for n in low if "twist" in n or "roll" in n]
    # rest 姿：上臂骨与水平面的夹角（T≈0°，A≈40~60°）
    def arm_angle():
        for side in ("upperarm", "upper_arm", "shoulder"):
            cands = [b for b in arm.bones if side in b.name.lower() and "twist" not in b.name.lower()]
            if cands:
                b = cands[0]
                v = (b.tail_local - b.head_local)
                if v.length < 1e-6:
                    continue
                # 与水平面夹角（忽略左右符号）
                ang = math.degrees(math.asin(abs(v.z) / v.length))
                return {"bone": b.name, "deg_from_horizontal": round(ang, 1)}
        return None
    return {
        "armature": arm_obj.name,
        "bone_count": len(bones),
        "finger_bone_count": len(fingers),
        "finger_bones": fingers[:24],
        "twist_bone_count": len(twists),
        "arm_angle": arm_angle(),
        "bones": bones,
    }


def mesh_report(mesh_obj):
    me = mesh_obj.data
    groups = [g.name for g in mesh_obj.vertex_groups]
    unweighted = 0
    max_inf = 0
    sum_inf = 0
    for v in me.vertices:
        n = len([g for g in v.groups if g.weight > 1e-5])
        if n == 0:
            unweighted += 1
        max_inf = max(max_inf, n)
        sum_inf += n
    mods = [{"type": m.type, "object": getattr(getattr(m, "object", None), "name", None)}
            for m in mesh_obj.modifiers]
    return {
        "mesh": mesh_obj.name,
        "verts": len(me.vertices),
        "polys": len(me.polygons),
        "tri_ratio": round(sum(1 for p in me.polygons if len(p.vertices) == 3) / max(1, len(me.polygons)), 3),
        "vertex_groups": len(groups),
        "unweighted_verts": unweighted,
        "max_influences": max_inf,
        "avg_influences": round(sum_inf / max(1, len(me.vertices)), 2),
        "modifiers": mods,
        "materials": [m.name for m in me.materials if m],
        "uv_layers": [u.name for u in me.uv_layers],
    }


def _iter_fcurves(act):
    """5.x 是分层槽位动作（layers/strips/channelbag），4.x 直接挂 act.fcurves。"""
    legacy = getattr(act, "fcurves", None)
    if legacy is not None:
        yield from legacy
        return
    for layer in getattr(act, "layers", []):
        for strip in getattr(layer, "strips", []):
            for bag in getattr(strip, "channelbags", []):
                yield from bag.fcurves


def action_report():
    out = []
    for act in bpy.data.actions:
        fr = act.frame_range
        fcs = list(_iter_fcurves(act))
        out.append({
            "name": act.name,
            "frame_range": [round(fr[0], 1), round(fr[1], 1)],
            "fcurves": len(fcs),
            "bones_animated": len({fc.data_path.split('"')[1] for fc in fcs if '"' in fc.data_path}),
        })
    return out


def main():
    args = argv_after_dashdash()
    if not args:
        print("用法: blender -b --python tools/rig/rig_fbx_dump.py -- <file.fbx> [--json out]", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    src = Path(args[0])
    out_json = None
    if "--json" in args:
        out_json = Path(args[args.index("--json") + 1])

    reset()
    bpy.ops.import_scene.fbx(filepath=str(src))

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]

    rep = {
        "file": str(src),
        "armatures": [bone_report(a) for a in arms],
        "meshes": [mesh_report(m) for m in meshes],
        "actions": action_report(),
        "objects": [{"name": o.name, "type": o.type, "parent": getattr(o.parent, "name", None)} for o in bpy.data.objects],
    }
    txt = json.dumps(rep, ensure_ascii=False, indent=1)
    if out_json:
        out_json.write_text(txt, encoding="utf-8")
        print(f"[ok] {out_json}")
        # 人读摘要
        print(f"骨架 {len(arms)} 个 / 网格 {len(meshes)} 个 / 动作 {len(rep['actions'])} 条")
        for a in rep["armatures"]:
            print(f"  {a['armature']}: {a['bone_count']} 骨, 手指骨 {a['finger_bone_count']}, "
                  f"twist {a['twist_bone_count']}, 上臂 {a['arm_angle']}")
        for m in rep["meshes"]:
            print(f"  {m['mesh']}: {m['verts']} 顶点 / {m['polys']} 面 (三角 {m['tri_ratio']*100:.0f}%), "
                  f"组 {m['vertex_groups']}, 未加权 {m['unweighted_verts']}, 最多影响 {m['max_influences']}")
        for act in rep["actions"]:
            print(f"  动作 {act['name']}: {act['frame_range']}, {act['fcurves']} 曲线, {act['bones_animated']} 骨")
    else:
        print(txt)


if __name__ == "__main__":
    main()
