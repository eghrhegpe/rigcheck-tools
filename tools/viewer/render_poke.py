# AI生成
"""render_poke.py — 把「露在外侧的裙三角」直接画成红色补片再渲染，肉眼核对口径

    blender -b --factory-startup -P render_poke.py -- <blend> <out.png> <ang> <rigid|spring> [ortho]

红色补片 = skirt_vis_core.poke() 判为「腿三角在裙面外侧」的裙三角，沿外法向外推 1.5mm
避免与本体 z-fighting。判断口径与 skirt_vis.py 完全同一实现。
"""
import json
import math
import os
import sys

import bpy
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from tools.gate.units_contract import waist_z  # noqa: E402
from mathutils import Vector
from core.poke_studio import setup_poke_studio  # noqa: E402
from riglib import clear_pose  # noqa: E402

import addon_utils
from skirt import skirt_vis_core as VC

argv = _argv()
src, out = argv[0], argv[1]
ang = float(argv[2]) if len(argv) > 2 else 45.0
state = argv[3] if len(argv) > 3 else "spring"
ortho = float(argv[4]) if len(argv) > 4 else 0.30

addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
arm = [o for o in sc.objects if o.type == "ARMATURE"][0]
sb = arm.data.vrm_addon_extension.spring_bone1

GARM = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
LEGS = [n for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
ob4 = bpy.data.objects.get("tripo_part_4")
BAND = np.array([(ob4.matrix_world @ v.co).z <= waist_z() for v in ob4.data.vertices]) if ob4 else None

clear_pose(arm, keep_mode=True)
th = arm.pose.bones["L_Thigh"]
cf = arm.pose.bones["L_Calf"]
th.rotation_mode = cf.rotation_mode = "XYZ"
th.rotation_euler[0] = math.radians(ang)
if ang >= 60:
    cf.rotation_euler[0] = math.radians(ang * 0.55)
sb.enable_animation = (state == "spring")
for f in range(1, 50):
    sc.frame_set(f)

GV, GF, _sg = VC.tris_of(GARM, keeps=[None, BAND] if BAND is not None else None)
LV, LF, _sl = VC.tris_of(LEGS, zclip=(0.395, 0.560))
dep, vis, (gc, gn, ga) = VC.poke(GV, GF, LV, LF)
print("POKE %s %g° 相交=%d 露=%d 面积=%.1fmm²" % (state, ang, len(dep), len(vis), float(ga[vis].sum())))

if len(vis):
    me = bpy.data.meshes.new("POKE")
    off = gn[vis] * 0.0015
    vs, fs = [], []
    for k, ti in enumerate(vis):
        a, b, c = GF[ti]
        base = len(vs)
        vs += [GV[a] + off[k], GV[b] + off[k], GV[c] + off[k]]
        fs.append((base, base + 1, base + 2))
    me.from_pydata([Vector(v) for v in vs], [], fs)
    me.update()
    ob = bpy.data.objects.new("POKE", me)
    sc.collection.objects.link(ob)
    mat = bpy.data.materials.new("POKEm")
    mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        if n.type != "OUTPUT_MATERIAL":
            nt.nodes.remove(n)
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs[0].default_value = (1.0, 0.08, 0.05, 1)
    em.inputs[1].default_value = 1.6
    nt.links.new(em.outputs[0], nt.nodes["Material Output"].inputs[0])
    me.materials.append(mat)
    for p in me.polygons:
        p.material_index = 0

if os.environ.get("HIDE_LEGS") == "1":
    for nm in LEGS:
        bpy.data.objects[nm].hide_render = True
if os.environ.get("HIDE_GARM") == "1":
    for nm in GARM:
        bpy.data.objects[nm].hide_render = True
print("POKE_OBJ", len(vis), "bounds", [round(x,3) for x in
      (np.min([v.co.z for v in me.vertices]) if len(vis) else 0, np.max([v.co.z for v in me.vertices]) if len(vis) else 0)])

setup_poke_studio(sc, ortho=ortho, bg=(0.03, 0.03, 0.04, 1), resolution=(560, 560))
sc.render.filepath = out
bpy.ops.render.render(write_still=True)
print("SHOT", out)
