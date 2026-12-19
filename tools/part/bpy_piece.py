# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import write_json  # noqa: E402
import argparse
import json

import bpy
import numpy as np


def clean():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def imp(path):
    bpy.ops.wm.obj_import(filepath=path, forward_axis="Y", up_axis="Z")
    return bpy.context.selected_objects[0]


def op_probe(args):
    clean()
    ob = imp(args.obj)
    co = np.array([v.co[:] for v in ob.data.vertices])
    mn, mx = co.min(0), co.max(0)
    print("PROBE", *(round(float(x), 4) for x in [*mn, *mx]),
          "faces", len(ob.data.polygons), flush=True)


def op_pack(args):
    clean()
    ob = imp(args.obj)
    me = ob.data
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(rotate=True, margin=args.margin)
    bpy.ops.object.mode_set(mode="OBJECT")
    out = [{"uv": [[round(me.uv_layers.active.data[li].uv[j], 6) for j in (0, 1)] for li in p.loop_indices],
            "w": [[round(me.vertices[v].co[i], 6) for i in range(3)] for v in p.vertices]}
           for p in me.polygons]
    fill = sum(abs((o["uv"][t][0] - o["uv"][0][0]) * (o["uv"][t + 1][1] - o["uv"][0][1])
                - (o["uv"][t + 1][0] - o["uv"][0][0]) * (o["uv"][t][1] - o["uv"][0][1])) / 2
            for o in out for t in range(1, len(o["uv"]) - 1))
    write_json(args.out, out)
    print("PACK fill", round(fill * 100, 1), "faces", len(out), flush=True)


def op_render(args):
    clean()
    objs = []
    for pair in args.pair:
        obj, tex = pair.split(":")[0], pair.split(":")[1]
        ob = imp(obj)
        img = bpy.data.images.load(tex)
        m = bpy.data.materials.new("m")
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        o = nt.nodes.new("ShaderNodeOutputMaterial")
        e = nt.nodes.new("ShaderNodeEmission")
        t = nt.nodes.new("ShaderNodeTexImage")
        t.image = img
        nt.links.new(t.outputs["Color"], e.inputs["Color"])
        nt.links.new(e.outputs["Emission"], o.inputs["Surface"])
        ob.data.materials.clear()
        ob.data.materials.append(m)
        objs.append(ob)

    from mathutils import Vector
    pts = [ob.matrix_world @ Vector(c) for ob in objs for c in ob.bound_box]
    mn = Vector((min(p[i] for p in pts) for i in range(3)))
    mx = Vector((max(p[i] for p in pts) for i in range(3)))
    ctr = (mn + mx) / 2
    size = max(mx - mn)

    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = args.samples
    sc.cycles.device = "CPU"
    sc.render.resolution_x = args.res
    sc.render.resolution_y = args.res
    vm = {"standard": "Standard", "agx": "AgX", "filmic": "Filmic", "raw": "Raw"}[args.view]
    sc.view_settings.view_transform = vm   # 显式声明，不设默认（§十八/§二十）
    sc.view_settings.look = "None"
    cam = bpy.data.objects.new("c", bpy.data.cameras.new("c"))
    sc.collection.objects.link(cam)
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = size * 1.12
    loc = ctr + Vector((max(size, 0.3), 0, 0))
    # 模型是 Y-up，而 Blender 世界是 Z-up：必须手工构造相机矩阵，否则画面旋转 90°
    from mathutils import Matrix
    cam.matrix_world = Matrix(((0, 0, 1, loc.x), (0, 1, 0, loc.y), (-1, 0, 0, loc.z), (0, 0, 0, 1)))
    print("AXES up=(0,1,0) forward=(-1,0,0)", flush=True)
    sc.camera = cam
    sc.render.filepath = args.out
    bpy.ops.render.render(write_still=True)
    print("RENDER", args.out, flush=True)


if __name__ == "__main__":
    import sys
    argv = _argv()
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="op", required=True)
    p1 = sub.add_parser("probe"); p1.add_argument("--obj", required=True)
    p2 = sub.add_parser("pack"); p2.add_argument("--obj", required=True); p2.add_argument("--out", required=True); p2.add_argument("--margin", type=float, default=0.002)
    p3 = sub.add_parser("render"); p3.add_argument("--out", required=True); p3.add_argument("--res", type=int, default=600); p3.add_argument("--samples", type=int, default=24); p3.add_argument("--pair", action="append", default=[]); p3.add_argument("--view", required=True)
    args = ap.parse_args(argv)
    {"probe": op_probe, "pack": op_pack, "render": op_render}[args.op](args)
