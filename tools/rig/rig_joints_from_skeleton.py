# -*- coding: utf-8 -*-
"""rig_joints_from_skeleton.py — 从现成骨架(Tripo FBX/GLB)反解 smart_metarig 的 joints.json
（替代 smart_joints.py 里「调 ARP AI exe」那一步；交付链不再经过 AutoRigPro 推理 exe。
--fbx 参数收 .fbx 也收 .glb/.gltf——莲只有带动作 GLB，42 骨版命名，docs/2026-12-08-joints_from_skeleton §四）

坐标对齐靠实测：把 OBJ 按 smart_metarig 同款流程导入（obj_import → remove_doubles →
rotation_euler=(90,0,90) → transform_apply），用同一批顶点「旋转前/后」的世界坐标做
Kabsch 刚体拟合（OBJ-raw-world → stageA），再套到关节上——不猜 euler 顺序，直接复刻
真实发生的变换。joints.json 值 = Rz(180)@stageA（smart_metarig 会对值做 ROT_BACK=Rz(-180)）。
侧别/朝向**默认按 41 骨 FBX 纪律**（L_* 落 −X、不额外换名）；42 骨 GLB 系谱（莲）是另一套约定
（朝向差 180°、L_* 落 +X），用 --yawprobe 看四候选读数后人定 --yaw / --swap yes——**不自动搜**
（T-pose 网格前后近对称，几何分打不开 yaw 0/180，实测会误伤 FBX 件，docs/2026-12-08-joints_from_skeleton §四）。

跑法（blender 5.2）：
  blender -b --factory-startup -P _rigcheck\\joints_from_skeleton.py -- \
      --obj <mesh.obj> --fbx <rig.fbx|rig.glb> --out joints.json [--diag diag.json] \
      [--yawprobe] [--yaw 0|90|180|270] [--swap yes|no]
"""
import sys
import json
import math

import bpy

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from riglib import argv_after_dashdash  # noqa: E402
from mathutils import Vector
from core import limits as LIM
from proc_io import write_json  # noqa: E402


def _parse(argv):
    d = {}
    for f in ("--obj", "--fbx", "--out", "--diag", "--yaw", "--swap"):
        if f in argv:
            d[f[2:]] = argv[argv.index(f) + 1]
    d["yawprobe"] = "--yawprobe" in argv   # 开关：打印四候选 yaw 的几何分供人判
    for req in ("obj", "fbx", "out"):
        if req not in d:
            # rc=2 才是硬失败（SystemExit(字符串) 会退成 1 假绿，fbx_to_obj 同注）
            print("[joints_from_skeleton] 缺 --%s" % req, file=sys.stderr)
            raise SystemExit(2)
    return d


def fbx_bones(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    # 莲等件只带动作 GLB（42 骨版，docs/2026-12-08-joints_from_skeleton §四）——按扩展名分发导入，读骨逻辑同一条
    if path.lower().endswith((".glb", ".gltf")):
        bpy.ops.import_scene.gltf(filepath=path)
    else:
        bpy.ops.import_scene.fbx(filepath=path)
    arm = next((o for o in bpy.context.scene.objects if o.type == "ARMATURE"), None)
    if arm is None:
        print("[joints_from_skeleton] 骨架文件无 armature: %s" % path, file=sys.stderr)
        raise SystemExit(2)
    mw = arm.matrix_world
    return {b.name: {"head": tuple(mw @ b.head_local), "tail": tuple(mw @ b.tail_local)}
            for b in arm.data.bones}


def obj_stageA(path):
    """按 smart_metarig 同款流程导入 OBJ，返回 (mesh, pre, post, z1, z2)。

    pre/post 是同一批顶点在「设置旋转前 / transform_apply 后」的世界坐标，用来拟合 T。
    """
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path)
    m = bpy.context.selected_objects[0]
    bpy.ops.object.select_all(action="DESELECT")
    m.select_set(True)
    bpy.context.view_layer.objects.active = m
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.mesh.remove_doubles(threshold=0.0001)
    bpy.ops.object.mode_set(mode="OBJECT")
    vs = m.data.vertices
    N = len(vs)
    step = max(1, N // 400)
    ids = list(range(0, N, step))[:500]
    pre = [m.matrix_world @ vs[i].co for i in ids]
    m.rotation_euler = (math.radians(90), 0, math.radians(90))
    bpy.ops.object.transform_apply(rotation=True)
    post = [m.matrix_world @ vs[i].co for i in ids]
    zs = [(m.matrix_world @ v.co).z for v in vs]
    return m, pre, post, min(zs), max(zs)


def mesh_closest(mesh, stageA):
    """每关节到网格表面的最近距离（mm）。resid 测不到「OBJ 与骨架不同帧/尺度」，
    这一项才是跨件真正的防线——docs/2026-12-08-joints_from_skeleton §三。"""
    mw_inv = mesh.matrix_world.inverted()
    diag = {}
    for k, v in stageA.items():
        p = Vector(v)
        hit, loc, nor, idx = mesh.closest_point_on_mesh(mw_inv @ p)
        dd = ((mesh.matrix_world @ loc) - p).length * 1000 if hit else -1.0
        diag[k] = {"stageA": [round(float(c), 4) for c in v], "closest_mm": round(dd, 2)}
    return diag


def main(argv=None):
    import numpy as np
    from joints import joints_from_skeleton_core as core

    a = _parse(argv if argv is not None else argv_after_dashdash())
    bones = fbx_bones(a["fbx"])
    raw = core.build_raw(bones)

    mesh, pre, post, z1, z2 = obj_stageA(a["obj"])
    R, t = core.kabsch(pre, post)
    preA = np.asarray([tuple(p) for p in pre], dtype=float)
    postA = np.asarray([tuple(p) for p in post], dtype=float)
    resid = float(np.max(np.linalg.norm((preA @ R.T + t) - postA, axis=1)))

    stageA = core.to_stageA(raw, R, t)
    yaw = int(a.get("yaw", 0))
    if yaw:
        # 骨架系谱的朝向可能与网格差 90/180/270（莲 42 骨 GLB，docs/2026-12-08-joints_from_skeleton §四）。
        # **不做自动择 yaw**：人形 T-pose 网格前后近对称，closest_mm 分不开 0/180
        # （2026-12-09 实测：芳乃自动搜索错选 180、打穿已提交管线）——须人看 --yawprobe 后指定。
        stageA = core.yaw_set(stageA, yaw, stageA["pelvis"])
    swap = a.get("swap", "no")
    if swap not in ("yes", "no"):
        print("[joints_from_skeleton] --swap 只收 yes/no，收到 %r" % swap, file=sys.stderr)
        raise SystemExit(2)
    stageA.pop("left_toe", None)   # 趾骨只喂 forward_dir 自证，不进 joints.json（17 键契约）
    stageA.pop("right_toe", None)
    joints, stageA = core.finalize(stageA, z2, swap=(swap == "yes"))
    miss = core.check_complete(joints)

    out = {"frame": "ARP(+Z up, facing -Y)", "top_view": "skeleton", "yaw_deg": yaw,
           "bbox": {"z1": round(float(z1), 5), "z2": round(float(z2), 5)}, "joints": joints}
    write_json(a["out"], out, indent=2)
    print("[joints_from_skeleton] %d joints -> %s  yaw=%d° T_fit_resid=%.3fmm bbox.z1=%.3f z2=%.3f"
          % (len(joints), a["out"], yaw, resid * 1000, z1, z2))
    if LIM.over("joints_from_skeleton", "fit_resid", resid):   # 原值 1.0m，口径待判（见 criteria）
        print("[joints_from_skeleton] WARN 刚体拟合残差 %.2fmm 偏大（OBJ 与骨架可能不同帧）" % (resid * 1000))
    if miss:
        print("[joints_from_skeleton] WARN 缺关节: %s" % miss)

    diag = mesh_closest(mesh, stageA)
    dd = sorted(v["closest_mm"] for v in diag.values())
    med = dd[len(dd) // 2]
    mx = dd[-1]
    print("[joints_from_skeleton] closest_mm 中位=%.1f 最大=%.1f（%s）"
          % (med, mx, max(diag, key=lambda k: diag[k]["closest_mm"])))
    if LIM.over("joints_from_skeleton", "closest", mx):
        print("[joints_from_skeleton] WARN 关节离网格最远 %.0fmm——OBJ 与骨架很可能不同帧/姿态不匹配"
              % mx, file=sys.stderr)
        if not yaw:
            print("[joints_from_skeleton] hint 骨架朝向与网格差转角？试 --yawprobe 后手动 --yaw 0|90|180|270",
                  file=sys.stderr)

    if a.get("yawprobe"):
        pivot = core.to_stageA(raw, R, t)["pelvis"]
        base = core.to_stageA(raw, R, t)
        for y in (0, 90, 180, 270):
            c = core.yaw_set(base, y, pivot) if y else base
            d = mesh_closest(mesh, c)
            vals = sorted(d[k]["closest_mm"] for k in core.REQUIRED if k in d)
            fd = (core.forward_dir(c["left_toe"], c["left_ankle"])
                  if "left_toe" in c else None)
            print("[yawprobe] yaw=%3d med=%.1f max=%.1f toe.y=%s" % (
                y, vals[len(vals) // 2], vals[-1],
                "无趾骨" if fd is None else "%+.2f" % fd[1]))
        print("[yawprobe] 注意：人形网格前后近对称，med 分不开 yaw=0/180——以 toe.y 与资产常识定夺")

    if a.get("diag"):
        write_json(a["diag"], diag, indent=2)
        print("[diag] %s" % a["diag"])
    return 0


if __name__ == "__main__":
    import os as _os
    sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
    main(argv_after_dashdash())
