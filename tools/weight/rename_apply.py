# -*- coding: utf-8 -*-
"""rename_apply.py — 按槽位表把骨架 + 顶点组改成目标家族命名，导出 GLB

用来做"换名后还能不能驱动"的实战验证：改名不动骨、不动权重。

    blender -b -P _rigcheck/rename_apply.py -- --glb x.glb --family vrm1 --out y.glb
    blender -b -P _rigcheck/rename_apply.py -- --glb x.glb --family mmd  --out z.glb

family: vrm1 | mmd | unity（槽名原样 camelCase）
"""
import sys, os, json, argparse
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
import bpy
from tools.rig.rig_name_map import SLOTS, map_names

argv = _argv()
ap = argparse.ArgumentParser()
ap.add_argument("--glb", required=True)
ap.add_argument("--family", default="vrm1")
ap.add_argument("--out", required=True)
a = ap.parse_args(argv)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=a.glb)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
m = map_names([b.name for b in arm.data.bones])

MMD = {"hips": "下半身", "spine": "上半身", "chest": "上半身2", "neck": "首", "head": "頭",
       "leftShoulder": "左肩", "leftUpperArm": "左腕", "leftLowerArm": "左ひじ", "leftHand": "左手首",
       "leftUpperLeg": "左足", "leftLowerLeg": "左ひざ", "leftFoot": "左足首", "leftToes": "左つま先",
       "rightShoulder": "右肩", "rightUpperArm": "右腕", "rightLowerArm": "右ひじ", "rightHand": "右手首",
       "rightUpperLeg": "右足", "rightLowerLeg": "右ひざ", "rightFoot": "右足首", "rightToes": "右つま先"}

dst = {}
for slot, bone in m.items():
    if slot in ("chest", "upperChest"):
        continue                      # 不造新骨，避免同名冲突
    n = slot if a.family in ("vrm1", "unity") else MMD.get(slot, slot)
    dst[bone] = n

# 先全部改成临时名，避免 A→B 撞上尚未改的 B
tmp = {b: "__tmp_%d" % i for i, b in enumerate(dst)}
for src, t in tmp.items():
    if src in arm.data.bones:
        arm.data.bones[src].name = t
for src, t in tmp.items():
    arm.data.bones[t].name = dst[src]
for o in meshes:
    for src, t in tmp.items():
        g = o.vertex_groups.get(t)
        if g:
            g.name = dst[src]

bpy.ops.export_scene.gltf(filepath=a.out, export_format="GLB", use_selection=False)
print("RENAMED %d bones -> %s : %s" % (len(dst), a.family, a.out), file=sys.stderr)
