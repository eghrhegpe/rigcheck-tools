# -*- coding: utf-8 -*-
"""stretch_view.py — 按「判定格」出一张拉伸图：只动一根骨，顶点按最大边拉伸比上色

    blender -b x.blend --python stretch_view.py -- --bone DEF-spine.002 --deg 70         [--focus body] [--out DIR] [--tag 名字] [--scale 0.34]

为什么要有（ADR-009 §二十.38）：闸门判红时 `_auto_section` 会切面图，但判绿/WARN 时
**一张图都没有**；而这次「假绿」正是绿在没有图的时候——判词看的那一行（max 9.45×、
p99.9 1.77×）是一小片腕背，躯干整片 2.95× 根本没出镜。这个工具只渲不判，
但渲的是**判词当前选中的那一格**，让图和判词对得上。

对比既有工具：`limb_probe` 是单骨段静息|摆后|差异三联（按骨段取景、只渲不判）；
`_auto_section` 是 FAIL 才出的切面；`heat_figs` 是权重分布。这里补的是「当前格 × 拉伸」。
"""
import bpy
import os
import sys
import numpy as np
from mathutils import Vector
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure_metrics as mm
import pose_sweep as ps
import render_common

from rigcheck_util import parse_kv_argv
o = parse_kv_argv()
bone = o.get("bone")
deg = float(o.get("deg", 70))
outdir = o.get("out", ".")
focus = o.get("focus") or ""
scale_close = float(o.get("scale", 0.34))
tag = o.get("tag") or (bone.replace("DEF-", "") + "_" + str(deg))
out_full = "%s/%s_full.png" % (outdir, tag)
out_close = "%s/%s_focus.png" % (outdir, tag)

meshes = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.data.vertices) > 200
          and any(md.type == 'ARMATURE' and md.object for md in o.modifiers)]
arm = next(md.object for md in meshes[0].modifiers if md.type == 'ARMATURE' and md.object)
rest = {o.name: ps._co(o) for o in meshes}
edges = {o.name: np.array([[e.vertices[0], e.vertices[1]] for e in o.data.edges]) for o in meshes}
l0 = {o.name: np.linalg.norm(rest[o.name][edges[o.name][:,0]] - rest[o.name][edges[o.name][:,1]], axis=1) for o in meshes}
keep = {o.name: mm.keep_mask(l0[o.name]) for o in meshes}

ps._clear(arm)
ps._pose2(arm, bone, deg, 0)
cur = {o.name: ps._co(o) for o in meshes}

def cmap(t):
    # 色带单源在 render_common.stretch_cmap（ADR §二十.39）
    return render_common.stretch_cmap(t)

for o in meshes:
    e = edges[o.name]; k = keep[o.name]
    l1 = np.linalg.norm(cur[o.name][e[:,0]] - cur[o.name][e[:,1]], axis=1)
    ratio = np.where(k, l1 / np.maximum(l0[o.name], mm.MIN_EDGE), np.nan)
    vmax = np.ones(len(o.data.vertices))
    ok = np.isfinite(ratio)
    np.maximum.at(vmax, e[ok,0], ratio[ok])
    np.maximum.at(vmax, e[ok,1], ratio[ok])
    att = o.data.color_attributes.get("stretch") or o.data.color_attributes.new(
        name="stretch", type='FLOAT_COLOR', domain='POINT')
    att.data.foreach_set("color", cmap(vmax).astype(np.float32).ravel())
    m = bpy.data.materials.new("S_" + o.name); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    a = nt.nodes.new("ShaderNodeVertexColor"); a.layer_name = "stretch"
    em = nt.nodes.new("ShaderNodeEmission"); em.inputs["Strength"].default_value = 1.0
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    nt.links.new(a.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    o.data.materials.clear(); o.data.materials.append(m)

for ob in list(bpy.data.objects):
    if ob.type in {"LIGHT", "CAMERA"}:
        bpy.data.objects.remove(ob, do_unlink=True)

# 口径走 render_common 单源（引擎/色彩/世界/太阳/相机/出图守门都在那边，ADR §二十.39）
sc = bpy.context.scene
render_common.setup_tex_eevee(sc, 900, 900)
cam, cam_d = render_common.create_ortho_cam(sc, "cam")

# 取图范围
allco = np.concatenate([cur[o.name] for o in meshes])
lo, hi = allco.min(0), allco.max(0)
ctr = Vector(((lo[0]+hi[0])/2, (lo[1]+hi[1])/2, (lo[2]+hi[2])/2))
H = float(hi[2]-lo[2])

def shoot(path, center, scale, loc=(0,-4,0), res=(900,1200)):
    cam_d.ortho_scale = scale
    cam.location = Vector(center) + Vector(loc)
    cam.rotation_mode='QUATERNION'
    cam.rotation_quaternion = (Vector(center)-cam.location).to_track_quat('-Z','Y')
    sc.render.resolution_x, sc.render.resolution_y = res
    render_common.render_to(sc, path, guard=False)

shoot(out_full, tuple(ctr), H*1.12, res=(760,1200))
# 特写：arm_R 与胸交界
c = cur[focus if focus in cur else sorted(cur, key=lambda k: len(cur[k]))[-1]]
clo, chi = c.min(0), c.max(0)
cc = tuple(((clo+chi)/2).tolist())
print("FOCUS", focus, "bbox", clo.round(3), chi.round(3), "ctr", [round(v,3) for v in cc])
shoot(out_close, cc, scale_close, loc=(0.2,-2.6,0.05), res=(900,900))
print("OK viz")
