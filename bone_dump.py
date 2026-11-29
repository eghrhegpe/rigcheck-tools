"""bone_dump.py — 逐帧导出骨骼世界坐标 + 深度 JSON（动画验收用数值通道）

    blender -b asset.blend --python _rigcheck/bone_dump.py -- --out bones.json [--step 2] [--deform-only 1]

来源：docs/012 §2.2「第一层 · 细节系统：不截图，传骨骼 JSON」——
逐帧截图给 AI 看会受遮挡骗且耗 token；改读每帧骨骼世界坐标（米制）后，
agent 直接对数字，不受遮挡影响。

与 anim_probe.py 口径同源：
  - 骨架/网格选择走 riglib.pick_armature / mesh_children（同一套"该看哪些网格"）
  - 中和双重形变 neutralize_double_deform（同 anim_probe，否则读数翻倍）
  - 换动作走 NLA 静音或 riglib.bind_action（同 anim_probe 的 track 名逻辑）

每帧一个 dict（JSON 数组）：
  {action, frame, depth_m, bones: {bone_name: [x, y, z, w, qx, qy, qz]}}
  - 世界坐标单位米；四元数分量 wxyz（Blender 序）
  - depth_m = 该资产全部变形网格顶点 z 跨度（米），一维"深度"近似

用法与约定：
  - 导出的是 pose 帧驱动后的骨骼世界矩阵（与 glb_probe / anim_probe 同口径），
    不是 rest——rest 全帧相同没有验收价值。
  - 想标记脚尖/武器尖端等"边界点"（012 §2.2 第二层虚拟骨）：在场景里加一根
    use_deform=False 的辅助骨命名 VIRT-xxx，本脚本导出全部 armature.bones，
    非变形骨的世界位置同样在里面（按名字取）。
  - 大资产帧数多时 JSON 会到 MB 级；--step 控制采样密度。

退出码：0 正常；2 无骨架或无动作。
"""
import json
import os
import sys
from datetime import datetime

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import (bind_action, clear_pose, mesh_children, neutralize_double_deform,  # noqa: E402
                    pick_armature)


import os as _rcu_os, sys as _rcu_sys
_rcu_sys.path.insert(0, _rcu_os.path.dirname(_rcu_os.path.abspath(__file__)))
from rigcheck_util import parse_kv_argv as opts  # noqa: E402  （R9-F2：CLI 解析唯一实现）


def main():
    o = opts()
    out = o.get("out", "bone_dump.json")
    step = int(o.get("step", 2))
    deform_only = o.get("deform-only") == "1"

    arm = pick_armature()
    if arm is None:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    meshes = mesh_children(arm)
    fixed = neutralize_double_deform(meshes)
    if fixed:
        print("DOUBLE_DEFORM 已中和: " + ", ".join(fixed))

    # 顶点 z 跨度用 rest 顶点（世界坐标）——深度只是给 AI 一个"画面纵深"感，
    # 验收主判据仍是骨骼坐标，所以不按帧重算网格
    zmin, zmax = np.inf, -np.inf
    for ob in meshes:
        dg = bpy.context.evaluated_depsgraph_get()
        ev = ob.evaluated_get(dg).data
        pos = np.empty(len(ev.vertices) * 3)
        ev.vertices.foreach_get("co", pos)
        pos = pos.reshape(-1, 3)
        m = np.array(ob.matrix_world)
        ones = np.ones((len(pos), 1))
        wco = (np.concatenate([pos, ones], axis=1) @ m.T)[:, :3]
        zmin = min(zmin, float(pos[:, 2].min()))
        zmax = max(zmax, float(pos[:, 2].max()))
    depth_span = round(zmax - zmin, 4)

    acts = list(bpy.data.actions)
    if not acts:
        print("NO_ACTIONS")
        return 2

    # 与 anim_probe 同款 NLA 处理（按 track 名静音，存名不存对象）
    nla_map = {}
    for t in getattr(arm.animation_data, "nla_tracks", []) or []:
        for st in t.strips:
            if st.action is not None:
                nla_map[st.action.name] = t.name

    bone_names = [b.name for b in arm.data.bones if (b.use_deform or not deform_only)]

    rows = []
    for act in acts:
        clear_pose(arm, keep_mode=True)
        if act.name in nla_map:
            arm.animation_data.action = None
            for t in arm.animation_data.nla_tracks:
                t.mute = (t.name != nla_map[act.name])
        else:
            _, _slot = bind_action(arm, act)
        f0, f1 = (int(round(x)) for x in act.frame_range)
        frames = list(range(f0, f1 + 1, step))
        for f in frames:
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()
            bpy.context.evaluated_depsgraph_get()
            mats = {}
            for b in arm.pose.bones:
                if deform_only and not b.bone.use_deform:
                    continue
                mw = b.matrix      # 世界矩阵（pose 已按帧驱动）
                loc = mw.translation
                rot = mw.to_quaternion()
                mats[b.name] = [round(float(loc[0]), 4), round(float(loc[1]), 4),
                                round(float(loc[2]), 4), round(float(rot.w), 4),
                                round(float(rot.x), 4), round(float(rot.y), 4),
                                round(float(rot.z), 4)]
            rows.append(dict(action=act.name, frame=f,
                             depth_m=depth_span,
                             bones=mats))
    for t in getattr(arm.animation_data, "nla_tracks", []) or []:
        t.mute = False

    report = dict(generated=datetime.now().isoformat(timespec="seconds"),
                  blend=bpy.data.filepath, armature=arm.name,
                  meshes=[p.name for p in meshes],
                  depth_span_m=depth_span,
                  bone_names=bone_names,
                  frames=rows)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False)
    print("BONE_DUMP actions=" + str([a.name for a in acts])
          + " frames=" + str(len(rows))
          + " bones=" + str(len(bone_names))
          + " depth_span=" + str(depth_span) + "m -> " + out)
    return 0


if __name__ == "__main__":
    sys.exit(main())