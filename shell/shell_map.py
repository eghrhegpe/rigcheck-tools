#!/usr/bin/env python3
"""shell_map.py — 连通壳着色渲染（分件图实证）

用法（需 Blender）：
  blender -b --factory-startup -P shell_map.py -- model.obj out.png \
      [--axis X|Y] [--highlight SHELL_ID] [--report shell_report.json]

- 用 mesh_topo.component_labels 拆连通壳，每壳一色渲染（Workbench VERTEX）
- --axis：相机所在轴（角色面朝方向决定侧向轴；Tripo 导出 obj 常见侧向轴为 Y）
- --highlight：只把指定壳染红、其余置灰，用于"某壳覆盖哪些部位"取证
- --report：输出 JSON（壳数、各壳顶点数、bbox、臂侧/躯干侧顶点计数）
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json
from mathutils import Vector
import argparse, collections, json, os, sys, colorsys, random
import bpy

def _args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("obj"); ap.add_argument("out")
    ap.add_argument("--axis", default="X", choices=["X", "Y"],
                help="相机所在轴（角色朝向轴）；侧向轴自动取另一根")
    ap.add_argument("--highlight", type=int, default=None)
    ap.add_argument("--report", default=None)
    ap.add_argument("--res", default="900x1100")
    return ap.parse_args(argv)


def load_obj(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path)
    return max([o for o in bpy.data.objects if o.type == "MESH"],
               key=lambda o: len(o.data.vertices))


def main():
    a = _args()
    from mesh import mesh_topo
    m = load_obj(a.obj)
    edges = [(e.vertices[0], e.vertices[1]) for e in m.data.edges]
    labels = mesh_topo.component_labels(len(m.data.vertices), edges)
    groups = collections.defaultdict(list)
    for v in m.data.vertices:
        groups[labels[v.index]].append(m.matrix_world @ v.co)

    lat_ch = "Y" if a.axis == "X" else "X"   # 侧向轴（垂直于朝向）
    rep = {"obj": a.obj, "shells": len(groups), "items": []}
    for sid, pts in sorted(groups.items(), key=lambda t: -len(t[1])):
        xs = [p.x for p in pts]; ys = [p.y for p in pts]; zs = [p.z for p in pts]
        arm = sum(1 for p in pts if abs(getattr(p, lat_ch.lower())) > 0.09
                  and 0.55 < p.z < 0.80)
        torso = sum(1 for p in pts if abs(getattr(p, lat_ch.lower())) <= 0.06
                    and 0.55 < p.z < 0.80)
        rep["items"].append({
            "shell": int(sid), "n": len(pts),
            "bbox_mm": [round(min(xs) * 1000), round(max(xs) * 1000),
                        round(min(ys) * 1000), round(max(ys) * 1000),
                        round(min(zs) * 1000), round(max(zs) * 1000)],
            "arm_verts": arm, "torso_verts": torso,
            "fused": arm > 20 and torso > 20,
        })

    attr = m.data.color_attributes.new(name="shell", type="FLOAT_COLOR", domain="POINT")
    random.seed(7)
    palette = {}
    for i, sid in enumerate(sorted(groups)):
        if a.highlight is None:
            palette[sid] = colorsys.hsv_to_rgb((i * 0.618) % 1.0, 0.55 + 0.2 * (i % 2), 0.85)
        else:
            palette[sid] = (0.85, 0.10, 0.10) if sid == a.highlight else (0.62, 0.62, 0.62)
    for v in m.data.vertices:
        r, g, b = palette[labels[v.index]]
        attr.data[v.index].color = (r, g, b, 1.0)

    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "FLAT"; sh.color_type = "VERTEX"; sh.show_cavity = False
    sc.render.resolution_x, sc.render.resolution_y = [int(x) for x in a.res.split("x")]
    pts = [m.matrix_world @ Vector(c) for c in m.bound_box]
    xs = [p.x for p in pts]; ys = [p.y for p in pts]; zs = [p.z for p in pts]
    h = max(zs) - min(zs)
    cam = bpy.data.cameras.new("C"); cam.type = "ORTHO"
    cam.ortho_scale = max(h, max(xs) - min(xs), max(ys) - min(ys)) * 1.15
    co = bpy.data.objects.new("C", cam); sc.collection.objects.link(co)
    cx, cy, cz = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2
    dist = 3.0
    if a.axis == "X":     # 相机在 +X 轴上，朝 -X 看
        co.location = (cx + dist, cy, cz); co.rotation_euler = (1.5708, 0, 1.5708)
    else:
        co.location = (cx, cy + dist, cz); co.rotation_euler = (1.5708, 0, 3.14159)
    sc.camera = co
    sc.render.filepath = a.out
    bpy.ops.render.render(write_still=True)

    big = [(it["shell"], it["n"]) for it in rep["items"][:6]]
    print("SHELLS", len(groups))
    print("BIG_SHELLS", big)
    print("FUSED", [it["shell"] for it in rep["items"] if it["fused"]])
    if a.report:
        write_json(a.report, rep, indent=2)
    print("RENDERED", a.out)


if __name__ == "__main__":
    main()
