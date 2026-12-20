"""权重/拉伸热力图：同一机位、同一画幅，把「宽混合是设计」和「拉伸落在哪」拍出来。

为什么要单独一个工具（ADR §二十.27）：known_fail 只留一句备注，复核时看不出
「四骨宽混合长什么样」。这里用顶点色 + 固定正交机位出图，蓝=0/红=1。

用法：
  blender -b A.blend --python weight_heat.py -- --mode weight --part head \
      --bones DEF-spine.001,DEF-spine.002,DEF-spine.003,DEF-spine.004 \
      --outdir D --z 0.70 --scale 0.34
  blender -b A.blend --python weight_heat.py -- --mode stretch --part head \
      --bone DEF-spine.003 --deg -70 --outdir D --z 0.70 --scale 0.34
"""
import tempfile
import sys
import os

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np

from core import pose_prims as ps    # noqa: E402
from core import pose as core_pose  # noqa: E402
import measure_metrics as mm  # noqa: E402
from rigcheck_util import parse_kv_argv  # noqa: E402


def _jet(v):
    """0→蓝、0.5→黄绿、1→红；输入 (N,) 0..1。"""
    v = np.clip(v, 0.0, 1.0)
    r = np.clip(1.5 - np.abs(4.0 * v - 3.0), 0.0, 1.0)
    g = np.clip(1.5 - np.abs(4.0 * v - 2.0), 0.0, 1.0)
    b = np.clip(1.5 - np.abs(4.0 * v - 1.0), 0.0, 1.0)
    return np.stack([r, g, b], axis=1)


def _paint(ob, val, name="viz"):
    me = ob.data
    attr = me.color_attributes.get(name) or me.color_attributes.new(name=name, type="FLOAT_COLOR", domain="POINT")
    rgba = np.ones((len(me.vertices), 4), dtype=np.float32)
    rgba[:, :3] = _jet(val)
    attr.data.foreach_set("color", rgba.ravel())
    me.color_attributes.active_color = attr
    return attr


def _mat(ob):
    m = bpy.data.materials.get("VIZ") or bpy.data.materials.new("VIZ")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    at = nt.nodes.new("ShaderNodeAttribute")
    at.attribute_name = "viz"
    nt.links.new(at.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    ob.data.materials.clear()
    ob.data.materials.append(m)


def _cam(zc, scale, px):
    sc = bpy.context.scene
    cam = bpy.data.objects.get("VIZCAM")
    if cam is None:
        cd = bpy.data.cameras.new("VIZCAM")
        cam = bpy.data.objects.new("VIZCAM", cd)
        bpy.context.collection.objects.link(cam)
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = scale
    cam.location = (0.0, -2.0, zc)
    cam.rotation_euler = (np.pi / 2, 0.0, 0.0)   # 从 -Y 看向 +Y（正面）
    sc.camera = cam
    sc.render.resolution_x = px
    sc.render.resolution_y = px
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = False
    sc.render.engine = "BLENDER_EEVEE"
    sc.render.image_settings.file_format = "PNG"
    sc.view_settings.view_transform = "Standard"
    w = bpy.data.worlds[0] if bpy.data.worlds else bpy.data.worlds.new("W")
    sc.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (0.80, 0.80, 0.80, 1.0)
        bg.inputs[1].default_value = 1.0


def _render(path):
    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    return path


def main():
    o = parse_kv_argv()
    mode = str(o.get("mode", "weight"))
    part = str(o.get("part", "head"))
    outdir = str(o.get("outdir", os.path.join(tempfile.gettempdir(), "heat")))
    os.makedirs(outdir, exist_ok=True)
    px = int(o.get("px", 520))
    zc, scale = float(o.get("z", 0.70)), float(o.get("scale", 0.34))
    ob = bpy.data.objects[part]
    for x in bpy.data.objects:
        if x.type == "MESH" and x.name != part:
            x.hide_render = True
    _cam(zc, scale, px)
    _mat(ob)
    if mode == "weight":
        bones = [b.strip() for b in str(o.get("bones", "")).split(",") if b.strip()]
        gi = {g.name: g.index for g in ob.vertex_groups}
        for b in bones:
            idx = gi.get(b)
            val = np.zeros(len(ob.data.vertices))
            if idx is not None:
                for vi, v in enumerate(ob.data.vertices):
                    for g in v.groups:
                        if g.group == idx:
                            val[vi] = g.weight
            _paint(ob, val)
            p = os.path.join(outdir, "w_%s.png" % b.replace(".", "-"))
            _render(p)
            print("HEAT %s %s max=%.2f" % (mode, p, float(val.max())))
    else:
        bone = str(o.get("bone", "DEF-spine.003"))
        deg = float(o.get("deg", -70.0))
        ps._clear(bpy.data.objects[[x.name for x in bpy.data.objects if x.type == "ARMATURE"][0]])
        arm = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
        if ps.BASE:
            core_pose.apply_base(arm, ps.BASE)
        ps._flush()
        rest = ps._co(ob)
        e = np.array([x.vertices[:] for x in ob.data.edges])
        b0 = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
        k = mm.keep_mask(b0)
        e2, b0k = e[k], b0[k]
        ps._pose2(arm, bone, deg, 0.0)
        cur = ps._co(ob)
        r = np.linalg.norm(cur[e2[:, 0]] - cur[e2[:, 1]], axis=1) / b0k
        val = np.ones(len(rest))
        for a, b, rr in zip(e2[:, 0], e2[:, 1], r):
            val[a] = max(val[a], rr)
            val[b] = max(val[b], rr)
        print("HEAT stretch max=%.2f p999=%.2f hot=%d" % (float(r.max()), float(np.quantile(r, 0.999)), int((r > 2.5).sum())))
        _paint(ob, (val - 1.0) / 2.5)      # 1.0×→蓝，3.5×→红
        p = os.path.join(outdir, "stretch_%s_%+d.png" % (bone.replace(".", "-"), int(deg)))
        _render(p)
        print("HEAT %s %s" % (mode, p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
