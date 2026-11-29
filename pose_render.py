"""pose_render.py — 把资产摆到指定动作的指定帧，用正交相机渲前/后/右三张

    blender -b asset.blend -P pose_render.py -- --action Wave --frame 21 --outdir _rigcheck/reports --tag v4_wave21

用途：探针给的是毫米数字，看不出"到底好不好看"。这个脚本只干一件事——把那一帧渲出来。
Workbench + MATERIAL 颜色，不布光，几秒出图；取景按包围盒，三视图同一标尺，可前后对比。
正面轴按骨架自动判（facing.py，docs/125），判不出才回退 -Y 惯例。
"""
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import pick_armature, mesh_children, bind_action, depsgraph_bbox, setup_ortho_camera  # noqa: E402


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）


import facing as facing_mod  # noqa: E402  （正面轴判据：docs/125「别硬编码朝向」）

def main():
    o = opts()
    outdir = o.get("outdir", ".")
    tag = o.get("tag", "pose")
    view_names = o.get("views", "front,back,right").split(",")

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)

    act_name = o.get("action")
    frame = int(o.get("frame", 1))
    if act_name:
        act = bpy.data.actions.get(act_name)
        if act is None:
            print(f"NO_ACTION {act_name}  have={[a.name for a in bpy.data.actions]}")
            return 2
        bind_action(arm, act)
        bpy.context.scene.frame_set(frame)
        print(f"ACTION {act_name} frame={frame}")
    else:
        print("REST pose")

    # 变形后的包围盒（先让 depsgraph 求值，否则拿的是静息位置）
    dg = bpy.context.evaluated_depsgraph_get()
    lo, hi = depsgraph_bbox(meshes, dg)

    center = (lo + hi) / 2
    height = float(hi[2] - lo[2])
    width = float(max(hi[0] - lo[0], hi[1] - lo[1]))
    scale = max(height, width) * 1.08
    print(f"bbox center=({center[0]:.3f},{center[1]:.3f},{center[2]:.3f}) "
          f"h={height:.3f} w={width:.3f} scale={scale:.3f}")

    cam = setup_ortho_camera(bpy.context.scene, center, scale)

    # 正面轴按骨架自动判（docs/125：硬编码 front=(0,-1,0) 曾让三视图全线渲反）；
    # 判不出（无骨架/无脚趾骨）回退 Blender 惯例 -Y 并如实打印来源。
    front_dir, side_dir, fsrc = (0.0, -1.0, 0.0), (1.0, 0.0, 0.0), "default(-Y)"
    try:
        info = facing_mod.detect_facing(arm)
    except Exception as e:
        info = {"ok": False, "reason": f"判据异常: {e}"}
    if info.get("ok"):
        f = info["facing_vec"]
        front_dir = (float(f[0]), float(f[1]), 0.0)
        side_dir = (-front_dir[1], front_dir[0], 0.0)
        fsrc = f"rig({info['facing']} via {info['toe_bone']})"
    else:
        print("FACING 自动判失败，回退 -Y:", info.get("reason"))
    print(f"FRONT_DIR {front_dir} side={side_dir} source={fsrc}")

    # 相机放在 center + 方向 × dist，朝 center 看（to_track_quat 与 shot_turnaround 同法）
    dist = max(height, width) * 3 + 1.0
    for vname in view_names:
        d = {"front": front_dir, "back": tuple(-x for x in front_dir),
             "right": side_dir, "left": tuple(-x for x in side_dir)}[vname]
        cam.location = Vector((center[0], center[1], center[2])) + Vector(d) * dist
        cam.rotation_euler = (Vector((center[0], center[1], center[2])) - cam.location).to_track_quat("-Z", "Y").to_euler()
        bpy.context.scene.render.filepath = os.path.join(outdir, f"{tag}_{vname}.png")
        bpy.ops.render.render(write_still=True)
        print(f"RENDER {bpy.context.scene.render.filepath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
