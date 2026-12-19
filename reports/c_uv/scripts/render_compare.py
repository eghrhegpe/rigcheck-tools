#!/usr/bin/env python3
"""前后渲染对照：高模贴原 basecolor 为参考，低模各路线 UV 贴同一张原图，同相机渲染并算 MAD。

用法（Blender 内）：
  blender -b --python render_compare.py -- --high <高模.obj> --tex <basecolor.jpg> \
      --routes R1=<r1.obj>,R2=<r2.obj>,R4=<r4.obj> --uid U005 --out <figures 目录>

输出：
  <uid>__high.png / <uid>__<route>.png
  <uid>__render.json  各路线 MAD（RGB 0..1 平均绝对差）
说明：R5 为新图集，原图无法按其 UV 映射，不纳入 basecolor 对照（报告注明限制）。
"""
import argparse
import json
import os
import sys

import bpy
import numpy as np


def clear_meshes():
    for ob in list(bpy.context.scene.objects):
        if ob.type == 'MESH':
            bpy.data.objects.remove(ob, do_unlink=True)


def framed_camera(obs):
    mn = np.array([1e9, 1e9, 1e9])
    mx = np.array([-1e9, -1e9, -1e9])
    from mathutils import Vector
    for o in obs:
        for b in o.bound_box:
            p = np.array(o.matrix_world @ Vector(b))
            mn = np.minimum(mn, p)
            mx = np.maximum(mx, p)
    ctr = (mn + mx) / 2
    size = float((mx - mn).max()) or 1.0
    cam_data = bpy.data.cameras.new('cam')
    cam = bpy.data.objects.new('cam', cam_data)
    bpy.context.scene.collection.objects.link(cam)
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = size * 1.12
    cam.location = ctr + np.array([2.2 * size, -0.28 * size, 0.10 * size])
    d = ctr - cam.location
    cam.rotation_euler = np.array(d) / np.linalg.norm(d)
    from mathutils import Vector
    cam.rotation_euler = Vector(d).to_track_quat('-Z', 'Y').to_euler()
    scn = bpy.context.scene
    scn.camera = cam
    return size


def make_textured_material(tex):
    mat = bpy.data.materials.new('tex')
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new('ShaderNodeOutputMaterial')
    bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
    img = nt.nodes.new('ShaderNodeTexImage')
    img.image = bpy.data.images.load(tex)
    img.interpolation = 'Linear'
    uv = nt.nodes.new('ShaderNodeUVMap')
    mesh = bpy.context.active_object
    if mesh is not None and mesh.data.uv_layers:
        uv.uv_map = mesh.data.uv_layers[0].name
    nt.links.new(uv.outputs['UV'], img.inputs['Vector'])
    nt.links.new(img.outputs['Color'], bsdf.inputs['Base Color'])
    nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])
    return mat


def setup_scene():
    scn = bpy.context.scene
    scn.render.engine = 'CYCLES'
    scn.cycles.device = 'CPU'
    scn.cycles.samples = 16
    scn.cycles.use_denoising = True
    scn.render.resolution_x = 512
    scn.render.resolution_y = 576
    scn.render.image_settings.file_format = 'PNG'
    sun = bpy.data.lights.new('sun', 'SUN')
    sun.energy = 3.0
    sun.angle = np.radians(15)
    so = bpy.data.objects.new('sun', sun)
    scn.collection.objects.link(so)
    so.rotation_euler = (np.radians(55), 0, np.radians(-35))
    fill = bpy.data.lights.new('fill', 'SUN')
    fill.energy = 1.2
    fo = bpy.data.objects.new('fill', fill)
    scn.collection.objects.link(fo)
    fo.rotation_euler = (np.radians(70), 0, np.radians(140))
    w = bpy.data.worlds.new('w')
    scn.world = w
    w.use_nodes = True
    w.node_tree.nodes['Background'].inputs[0].default_value = (0.86, 0.88, 0.9, 1)
    w.node_tree.nodes['Background'].inputs[1].default_value = 1.0


def render_obj(obj_path, mat, out_png):
    clear_meshes()
    bpy.ops.wm.obj_import(filepath=obj_path)
    obs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
    for o in obs:
        o.data.materials.append(mat)
    framed_camera(obs)
    bpy.context.scene.render.filepath = out_png
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(out_png)
    arr = np.asarray(img.pixels, dtype=np.float32).reshape(-1, 4)[:, :3]
    bpy.data.images.remove(img)
    return arr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--high', required=True)
    ap.add_argument('--tex', required=True)
    ap.add_argument('--routes', required=True)
    ap.add_argument('--uid', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args(sys.argv[sys.argv.index('--') + 1:])

    os.makedirs(args.out, exist_ok=True)
    setup_scene()
    mat = make_textured_material(args.tex)

    ref_png = os.path.join(args.out, '%s__high.png' % args.uid)
    ref = render_obj(args.high, mat, ref_png)

    routes = {}
    for pair in args.routes.split(','):
        name, path = pair.split('=')
        routes[name] = path

    report = {}
    for name, path in routes.items():
        png = os.path.join(args.out, '%s__%s.png' % (args.uid, name))
        arr = render_obj(path, mat, png)
        mad = float(np.abs(ref - arr).mean())
        report[name] = dict(mad=round(mad, 4), png=os.path.basename(png))
        print('RENDER', args.uid, name, 'MAD=%.4f' % mad, flush=True)

    json.dump(report, open(os.path.join(args.out, '%s__render.json' % args.uid), 'w'),
              ensure_ascii=False, indent=1)


if __name__ == '__main__':
    main()
