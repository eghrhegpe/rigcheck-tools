"""中袖塌陷对照实验：baseline / 保体积(DQ) / 刚性权重。

用法：blender -b --factory-startup -P tools/rig/rig_puff_lab.py -- <w.blend> <outdir>
逐变体：抬上臂 ±60°，输出 front 渲染 + 中袖"刚体残差"（相对绕肩点整体旋转的偏差）。
"""
import tempfile
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_index_map  # noqa: E402
from rigcheck_util import write_json  # noqa: E402

import riglib
import bpy, sys, os, json, math
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from core.eval import rest_world_array, vert_array  # noqa: E402  （唯一实现：core/eval.py）
from mathutils import Matrix, Vector, Quaternion

argv = _argv()
src, outdir = argv[0], argv[1]
os.makedirs(outdir, exist_ok=True)

bpy.ops.wm.open_mainfile(filepath=src)
rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
mesh = riglib.pick_biggest_mesh([o for o in bpy.data.objects if o.type == "MESH"])
me = mesh.data; Mw = mesh.matrix_world
P0 = rest_world_array(mesh)
span = P0.max(0) - P0.min(0)
up = int(np.argmax(span)); rest = [i for i in range(3) if i != up]
lat = rest[int(np.argmax([span[i] for i in rest]))]
dep = [i for i in range(3) if i not in (up, lat)][0]
H = float(span[up]); lo = float(P0[:, up].min())
pid = np.zeros(len(P0), dtype=np.int64)
if me.attributes.get("part"):
    me.attributes["part"].data.foreach_get("value", pid)
ua = np.isin(pid, (5, 6))            # 中袖
sleeve = np.isin(pid, (12, 13))

mod = [m for m in mesh.modifiers if m.type == "ARMATURE"][0]


def clear_pose():
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = Quaternion((1, 0, 0, 0))
    bpy.context.view_layer.update()


def swing(deg):
    """绕世界 lat 轴转，左右反号。"""
    riglib.swing_upper_arms(rig, deg, dep)


def verts():
    return vert_array(mesh, world=True)           # core.eval.vert_array：唯一实现


def render(tag):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "SINGLE"
    sc.display.shading.single_color = (0.78, 0.78, 0.80)
    sc.render.resolution_x, sc.render.resolution_y = 760, 560
    if "PUFF_CAM" not in bpy.data.objects:
        cd = bpy.data.cameras.new("PUFF_CAM"); cd.type = "ORTHO"
        c = bpy.data.objects.new("PUFF_CAM", cd); sc.collection.objects.link(c)
    cam = bpy.data.objects["PUFF_CAM"]; sc.camera = cam
    arm_len = 0.0
    for sfx in (".L", ".R"):
        ch = ["DEF-upper_arm" + sfx, "DEF-forearm" + sfx, "DEF-hand" + sfx]
        if all(c in rig.data.bones for c in ch):
            h = rig.matrix_world @ rig.data.bones[ch[0]].head_local
            t = rig.matrix_world @ rig.data.bones[ch[2]].tail_local
            arm_len = max(arm_len, (t - h).length)
    top = max(float(P0[:, up].max()), lo + H * 0.60 + arm_len)
    height_need = top - lo
    centre = [(float(P0[:, i].max()) + float(P0[:, i].min())) / 2 for i in range(3)]
    centre[up] = (top + lo) / 2
    c0 = Vector(centre)
    cam.data.ortho_scale = max(float(span[lat]) * 1.15, height_need * (760.0 / 560.0) * 1.15)
    ax = Vector((0, 0, 0)); ax[dep] = 1.0
    cam.location = c0 + ax * 2.0
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = ax.to_track_quat("Z", "Y")
    sc.render.filepath = os.path.join(outdir, "puff_%s.png" % tag)
    bpy.ops.render.render(write_still=True)


def rigid_residual(cur, deg):
    """中袖顶点相对"绕肩点整体转 deg"的残差（mm）。"""
    out = {}
    for sfx, sgn in ((".L", 1), (".R", -1)):
        b = rig.data.bones["DEF-upper_arm" + sfx]
        piv = rig.matrix_world @ b.head_local
        sel = ua & ((P0[:, lat] - float(piv[lat])) * sgn > 0)
        idx = np.where(sel)[0]
        R = np.array(Matrix.Rotation(math.radians(deg * sgn), 3, "XYZ"[dep]))
        pred = (P0[idx] - np.array(piv)) @ R.T + np.array(piv)
        out[sfx] = np.linalg.norm(cur[idx] - pred, axis=1) * H * 1000
    return out


def set_weights(kind):
    gi = group_index_map(mesh)
    uaL, uaR = gi["DEF-upper_arm.L"], gi["DEF-upper_arm.R"]
    ch = gi["DEF-chest"]
    fa = [gi[n] for n in ("DEF-forearm.L", "DEF-forearm.R")]
    for v in me.vertices:
        if pid[v.index] not in (5, 6):
            continue
        side = uaL if (P0[v.index, lat] - (Mw @ rig.data.bones["DEF-upper_arm.L"].head_local)[lat]) > 0 else uaR
        if kind == "rigid":
            for g in list(v.groups):
                mesh.vertex_groups[g.group].remove([v.index])
            mesh.vertex_groups[side].add([v.index], 1.0, "REPLACE")
    bpy.context.view_layer.update()


report = {}
for variant in ("baseline", "dq", "rigid", "rigid+dq"):
    if os.path.exists(os.path.join(tempfile.gettempdir(), "puff_src.blend")):
        pass
    bpy.ops.wm.open_mainfile(filepath=src)
    rig = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    mesh = riglib.pick_biggest_mesh([o for o in bpy.data.objects if o.type == "MESH"])
    me = mesh.data; Mw = mesh.matrix_world
    mod = [m for m in mesh.modifiers if m.type == "ARMATURE"][0]
    pid = np.zeros(len(P0), dtype=np.int64)
    if me.attributes.get("part"):
        me.attributes["part"].data.foreach_get("value", pid)
    ua = np.isin(pid, (5, 6))
    if variant.startswith("rigid"):
        set_weights("rigid")
    mod.use_deform_preserve_volume = variant.endswith("dq") or variant == "dq"
    clear_pose()
    render(variant + "_rest")
    swing(60)
    cur = verts()
    res = rigid_residual(cur, 60)
    render(variant + "_up60")
    report[variant] = {k: dict(p50=float(np.percentile(v, 50)), p95=float(np.percentile(v, 95)),
                               max=float(v.max())) for k, v in res.items()}
    print("PUFF", variant, json.dumps(report[variant]))
    clear_pose()

write_json(os.path.join(outdir, "puff_report.json"), report, indent=1)
print("PUFF_DONE")
