# -*- coding: utf-8 -*-
"""tools/viewer/stretch_view.py — 按「判定格」出一张拉伸图：只动一根骨，顶点按最大边拉伸比上色

    blender -b x.blend --python tools/viewer/stretch_view.py -- --bone DEF-spine.002 --deg 70         [--focus body] [--out DIR] [--tag 名字] [--scale 0.34]

为什么要有（ADR-009 §二十.38）：闸门判红时 `_auto_section` 会切面图，但判绿/WARN 时
**一张图都没有**；而这次「假绿」正是绿在没有图的时候——判词看的那一行（max 9.45×、
p99.9 1.77×）是一小片腕背，躯干整片 2.95× 根本没出镜。这个工具只渲不判，
但渲的是**判词当前选中的那一格**，让图和判词对得上。

对比既有工具：`limb_probe` 是单骨段静息|摆后|差异三联（按骨段取景、只渲不判）；
`_auto_section` 是 FAIL 才出的切面；`heat_figs` 是权重分布。这里补的是「当前格 × 拉伸」。
"""
import tempfile
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import bpy
import os
import sys
import numpy as np
from mathutils import Vector, Matrix
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import measure_metrics as mm
from core import pose_prims as ps
from core import render_common
from core.view_cam import aim_at  # noqa: E402
from core import pose_util

SPINE = ["DEF-spine.001", "DEF-spine.002", "DEF-spine.003",
         "DEF-spine.004", "DEF-spine.005", "DEF-spine.006"]

from rigcheck_util import parse_kv_argv
from core.mesh_scan import mesh_edges  # noqa: E402
o = parse_kv_argv()
bone = o.get("bone")
deg = float(o.get("deg", 70))
degz = float(o.get("deg-z", 0))
degy = float(o.get("deg-y", 0))
outdir = o.get("out", ".")
focus = o.get("focus") or ""
scale_close = float(o.get("scale", 0.34))
tag = o.get("tag") or ((bone or "chain").replace("DEF-", "") + "_" + str(deg)
                        + ("" if (degz or degy) else ""))
VIEW = str(o.get("view", "front")).lower()   # 先存住：下面列表推导里的 o 会被 bpy 对象覆盖
GLB = str(o.get("glb", ""))
out_full = "%s/%s_full.png" % (outdir, tag)
out_close = "%s/%s_focus.png" % (outdir, tag)

if GLB not in ("", "0", "false"):
    # glb 口径：blend 里 DEF 骨被 COPY_TRANSFORMS 钉住，直接掰 DEF 只动局部；
    # 导出重导入后才是「无约束骨链」，链式累加与引擎一致（同 chain_gate）。
    bpy.ops.export_scene.gltf(filepath=os.path.join(tempfile.gettempdir(), "stretch_rest.glb"), export_format="GLB",
                              export_skins=True, export_all_influences=False,
                              export_materials="NONE", use_selection=False)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=os.path.join(tempfile.gettempdir(), "stretch_rest.glb"))

meshes = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.data.vertices) > 200
          and any(md.type == 'ARMATURE' and md.object for md in o.modifiers)]
arm = next(md.object for md in meshes[0].modifiers if md.type == 'ARMATURE' and md.object)
rest = {o.name: ps._co(o) for o in meshes}
edges = {o.name: mesh_edges(o.data) for o in meshes}
l0 = {o.name: np.linalg.norm(rest[o.name][edges[o.name][:,0]] - rest[o.name][edges[o.name][:,1]], axis=1) for o in meshes}
keep = {o.name: mm.keep_mask(l0[o.name]) for o in meshes}

chain = int(o.get("chain", 0) or 0)
total = float(o.get("total", deg))
ps._clear(arm)
if chain:
    # 整链摊派：总角均摊到前 N 节脊柱，每节绕自身世界 X 轴转（同 chain_gate 口径）
    bones = [b for b in SPINE[:chain] if b in arm.pose.bones]
    each = total / max(len(bones), 1)
    R = Matrix.Rotation(np.radians(each), 3, "X")
    for b in bones:
        pb = arm.pose.bones[b]
        pose_util.mute(pb)
        m = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (m.inverted() @ R @ m).to_quaternion()
    ps._flush()
    _b = bpy.data.objects.get("body")
    if _b is not None:
        _d = np.linalg.norm(ps._co(_b) - rest["body"], axis=1).max() if "body" in rest else 0
        print("CHAINPOSE", arm.name, len(bones), "applied", sum(1 for b in bones if b in arm.pose.bones),
              round(each, 2), "delta_max_mm", round(float(_d) * 1000, 1))
else:
    ps._pose2_xyz(arm, bone, deg, degy, degz)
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

_view = VIEW
_LOC = {"front": (0, -4, 0), "back": (0, 4, 0), "side": (4, 0, 0)}.get(_view, (0, -4, 0))


def shoot(path, center, scale, loc=_LOC, res=(900,1200)):
    cam_d.ortho_scale = scale
    cam.location = Vector(center) + Vector(loc)
    cam.rotation_mode='QUATERNION'
    aim_at(cam, center, quat=True)
    sc.render.resolution_x, sc.render.resolution_y = res
    render_common.render_to(sc, path, guard=False)

shoot(out_full, tuple(ctr), H*1.12, res=(760,1200))
# 特写：arm_R 与胸交界
c = cur[focus if focus in cur else sorted(cur, key=lambda k: len(cur[k]))[-1]]
clo, chi = c.min(0), c.max(0)
cc = tuple(((clo+chi)/2).tolist())
print("FOCUS", focus, "bbox", clo.round(3), chi.round(3), "ctr", [round(v,3) for v in cc])
_cl = (_LOC[0] * 0.65 + (0.2 if _view == "front" else 0), _LOC[1] * 0.65, 0.05)
_at = str(o.get("at", "")).strip()
if _at:
    # `--at x,y,z`：特写镜头钉在世界坐标上（腋窝/领口这类「件 bbox 中心不在坏点」的位置）
    cc = tuple(float(v) for v in _at.split(","))
    print("AT", cc, "scale", scale_close)
shoot(out_close, cc, scale_close, loc=_cl, res=(900,900))
print("OK viz")
