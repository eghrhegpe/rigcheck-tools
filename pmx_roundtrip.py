"""pmx_roundtrip — 把一个 PMX 走一遍「Blender mmd_tools 导入 → glTF 导出」，
量清楚路上丢了多少东西。

为什么要它：PMX 合集能当预算分布的样本，但当不了闸门的「已知良好对照组」——
因为 PMX 的 IK / 付与 / SDEF / 刚体在 glTF 里都不存在，中间还要过 Blender。
这个脚本就是把「过一遍会变成什么」变成数字：骨数、权重、表情、材质各剩多少。

用法（在 Blender 里跑，不是裸 Python）：
  blender -b --python _rigcheck/pmx_roundtrip.py -- --pmx x.pmx --out x.glb
  blender -b --python _rigcheck/pmx_roundtrip.py -- --pmx x.pmx --out x.glb --scale 0.08 --no-export

输出：一行 JSON（stdout），字段见 report。
"""
import json
import sys
from pathlib import Path

import bpy


def _argv():
    argv = sys.argv
    return argv[argv.index("--") + 1:] if "--" in argv else []


def mesh_stats():
    """只统计真骨架网格，口径与 riglib.mesh_children 一致：有骨架修改器。"""
    out = {"meshes": 0, "verts": 0, "tris": 0, "vgroups": 0, "materials": 0,
           "shape_keys": 0, "influences": {}, "zero_weight_verts": 0, "named_objs": []}
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        has_arm = any(m.type == "ARMATURE" for m in ob.modifiers)
        if not has_arm:
            continue
        me = ob.data
        out["meshes"] += 1
        out["verts"] += len(me.vertices)
        out["tris"] += sum(max(len(p.vertices) - 2, 0) for p in me.polygons)
        out["vgroups"] += len(ob.vertex_groups)
        out["materials"] = len({s.material.name for s in ob.material_slots if s.material})
        if me.shape_keys:
            out["shape_keys"] = max(out["shape_keys"], len(me.shape_keys.key_blocks) - 1)
        for v in me.vertices:
            n = sum(1 for g in v.groups if g.weight > 0)
            out["influences"][n] = out["influences"].get(n, 0) + 1
            if n == 0:
                out["zero_weight_verts"] += 1
        out["named_objs"].append(ob.name)
    return out


def arm_stats():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    bones = sum(len(a.data.bones) for a in arms)
    ik = sum(1 for a in arms for c in a.pose.bones if any(k.type == "IK" for k in c.constraints))
    deform = sum(1 for a in arms for b in a.data.bones if b.use_deform)
    return {"armatures": len(arms), "bones": bones, "deform_bones": deform, "ik_constraints": ik}


def main():
    args = _argv()
    pmx = Path(args[args.index("--pmx") + 1])
    out = Path(args[args.index("--out") + 1]) if "--out" in args else None
    scale = float(args[args.index("--scale") + 1]) if "--scale" in args else 0.08
    do_export = "--no-export" not in args
    report = {"pmx": str(pmx), "scale": scale, "bytes_in": pmx.stat().st_size}

    # 不 read_factory_settings：那会把扩展一起卸掉，mmd_tools 的操作符当场消失。
    # 手动清空场景即可。
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    try:
        bpy.ops.mmd_tools.import_model(
            filepath=str(pmx), scale=scale, types={"MESH", "ARMATURE", "MORPHS"},
            clean_model=True, remove_doubles=False,
            fix_ik_links=True, apply_bone_fixed_axis=True,
            rename_bones=False, use_underscore=False, log_level="ERROR",
        )
    except Exception as e:  # 版本不兼容就在这一步现原形
        report["import_error"] = f"{type(e).__name__}: {e}"
        print("JSON " + json.dumps(report, ensure_ascii=False))
        return 1

    report["scene"] = mesh_stats()
    report["rig"] = arm_stats()
    # 身高：绑定网格的联合包围盒（与 probe_deform 同口径）
    zs = [ob.matrix_world @ v.co for ob in bpy.data.objects
          if ob.type == "MESH" and any(m.type == "ARMATURE" for m in ob.modifiers)
          for v in ob.data.vertices]
    if zs:
        report["height_m"] = round(max(v.z for v in zs) - min(v.z for v in zs), 4)

    blend = Path(args[args.index("--blend") + 1]) if "--blend" in args else None
    if blend:
        bpy.ops.wm.save_as_mainfile(filepath=str(blend))
        report["blend"] = str(blend)

    if do_export and out:
        for ob in bpy.data.objects:
            ob.select_set(True)
        bpy.ops.export_scene.gltf(
            filepath=str(out), export_format="GLB", use_selection=True,
            export_skins=True, export_morph=True, export_animations=False,
            export_apply=False, export_yup=True,
        )
        report["glb"] = str(out)
        report["bytes_out"] = out.stat().st_size if out.exists() else None

    print("JSON " + json.dumps(report, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
