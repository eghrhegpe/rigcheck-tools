"""A0 判据负控测试：交付骨架远端手链必须判红，41 骨源件必须判绿。

用法: blender -b --factory-startup -P tests/test_a0.py
"""
import sys, os, time
from pathlib import Path
import bpy

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from core.geom import bone_available
from paths_hash import asset_path, dist_path

ROOT = dist_path("千恋万花-丛雨/私服/绑定工作区（tripo-p2.0）/congyu_sym_animated.blend")
SRC = asset_path("千恋万花-丛雨/私服/生成源（tripo3d-p2）/智能网格/丛雨-和服-动作带贴图.fbx")


def world_pts(rig, mesh):
    mw, ow = rig.matrix_world, mesh.matrix_world
    return [ow @ v.co for v in mesh.data.vertices]


def run(path, bone_names, fbx=False):
    if fbx:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=path)
    else:
        bpy.ops.wm.open_mainfile(filepath=path)
    rig = max((o for o in bpy.data.objects if o.type == "ARMATURE"), key=lambda r: len(r.data.bones))
    mesh = max((m for m in bpy.data.objects if m.type == "MESH"), key=lambda m: len(m.data.vertices))
    co = world_pts(rig, mesh)
    out = {}
    for bn in bone_names:
        b = rig.data.bones.get(bn)
        if not b:
            out[bn] = None
            continue
        h, t = rig.matrix_world @ b.head_local, rig.matrix_world @ b.tail_local
        out[bn] = bone_available(co, h, t)
    return out


fails = []
t0 = time.time()
bad = {}
if Path(ROOT).is_file():
    bad = run(str(ROOT), ["ORG-hand.L", "DEF-hand.L", "DEF-f_pinky.03.L"])
    for bn, r in bad.items():
        if r and r["ok"]:
            fails.append("交付骨架 %s 竟判绿（a0=%d ratio=%.2f）" % (bn, r["a0"], r["ratio"]))
else:
    print("SKIP 交付骨架不存在：%s" % ROOT)
good = {}
if Path(SRC).is_file():
    good = run(str(SRC), ["L_Hand", "R_Hand"], fbx=True)
    for bn, r in good.items():
        if not r or not r["ok"]:
            fails.append("源件 %s 判红（%s）" % (bn, r))
else:
    print("SKIP 源件不存在：%s" % SRC)

print("TEST a0 delivery:", {k: (v["a0"], round(v["ratio"], 2)) for k, v in bad.items() if v})
print("TEST a0 source  :", {k: (v["a0"], round(v["ratio"], 2)) for k, v in good.items() if v})
print("TEST a0 %s (%.1fs)" % ("PASS" if not fails else "FAIL", time.time() - t0))
for f in fails:
    print("  !!", f)
sys.exit(1 if fails else 0)
