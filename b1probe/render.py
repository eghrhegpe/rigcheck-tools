"""b1probe.render — B1 五官件在头/发上的固定机位渲染（Blender 侧）。

收编此前 `/tmp/render_head*.py` 的一次性逻辑：
- B1 件 + 脸 + 发的加载顺序；
- 件用 emission 贴 atlas，脸/发用平色；
- 正交相机、`ortho=0.1827`、以 B1 件 bbox 中心取景；
- front / side45 两个机位共用同一套矩阵。

CLI（Blender）：
  blender -b -P b1probe/render.py -- \
    --face face.obj --hair hair.obj --feat b1_v3_features.obj \
    --atlas b1_v3_atlas.png --out out.png --view front
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402  工具仓根唯一来源
ROOT = TOOL_REPO_ROOT
from tools.viewer import render_common  # noqa: E402


def _load_meshes(paths):
    groups = []
    for path in paths:
        before = set(bpy.data.objects)
        bpy.ops.wm.obj_import(filepath=str(path))
        groups.append([o for o in bpy.data.objects
                       if o not in before and o.type == "MESH"])
    return groups


def _flat(objs, color):
    for ob in objs:
        m = bpy.data.materials.new("flat")
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = (*color, 1)
        nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
        ob.data.materials.clear()
        ob.data.materials.append(m)


def _textured(objs, tex):
    img = bpy.data.images.load(str(tex), check_existing=True)
    m = bpy.data.materials.new("atlas")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    tx = nt.nodes.new("ShaderNodeTexImage")
    tx.image = img
    tx.interpolation = "Linear"
    nt.links.new(tx.outputs["Color"], em.inputs["Color"])
    nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
    for ob in objs:
        ob.data.materials.clear()
        ob.data.materials.append(m)


def _bbox_center(objs):
    pts = [ob.matrix_world @ Vector(c) for ob in objs for c in ob.bound_box]
    mn = Vector((min(p[i] for p in pts) for i in range(3)))
    mx = Vector((max(p[i] for p in pts) for i in range(3)))
    return (mn + mx) / 2, max(mx - mn)


def _camera_matrix(center, size, view):
    """front = +X 看 -X；side45 = 绕竖轴 Z 转 45°，up=Z。"""
    if view == "front":
        th = 0.0
    elif view == "side45":
        th = math.radians(45.0)
    else:
        raise ValueError(f"unknown view {view}")
    ca, sa = math.cos(th), math.sin(th)
    # local X=right, local Y=up(Z), local Z=backward
    return Matrix(((-sa, 0, ca, center.x + 2 * size * ca),
                   (ca, 0, sa, center.y + 2 * size * sa),
                   (0, 1, 0, center.z),
                   (0, 0, 0, 1)))


def render(face, hair, feat, atlas, out, view="front", res=1024, ortho=0.1827,
           samples=16):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    groups = _load_meshes([face, hair, feat])
    _flat(groups[0], (0.97, 0.84, 0.78))
    _flat(groups[1], (0.98, 0.91, 0.88))
    _textured(groups[2], atlas)

    center, size = _bbox_center(groups[2])
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = samples
    sc.cycles.device = "CPU"
    sc.render.resolution_x = res
    sc.render.resolution_y = res
    sc.render.resolution_percentage = 100
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    sc.render.film_transparent = True

    cam, cam_data = render_common.create_ortho_cam(sc, "cam")
    cam_data.ortho_scale = ortho
    cam.matrix_world = _camera_matrix(center, size, view)
    sc.camera = cam
    sc.render.filepath = str(out)
    bpy.ops.render.render(write_still=True)
    return {"out": str(out), "view": view, "ortho": ortho, "res": res,
            "feat_center": list(center), "feat_size": size}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--face", required=True)
    ap.add_argument("--hair", required=True)
    ap.add_argument("--feat", required=True)
    ap.add_argument("--atlas", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--view", choices=("front", "side45"), default="front")
    ap.add_argument("--res", type=int, default=1024)
    ap.add_argument("--ortho", type=float, default=0.1827)
    ns = ap.parse_args(argv)
    info = render(ns.face, ns.hair, ns.feat, ns.atlas, ns.out, ns.view, ns.res, ns.ortho)
    print("RENDER", info)


if __name__ == "__main__":
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    raise SystemExit(main(raw))
