"""split_head_body.py — 本地头身分离（Blender bisect + 补洞），产出可单独上传 Tripo 的头件。

回收自 `rigcheck-binding/千恋万花-常陆茉子/绑定过程石山/uv_conncomp_20261202/cut_head.py`（2026-12-03，
来源见 docs/1008 §四）。改造点：参数走 argparse 通道（去 argv 手抓）、outdir 绝对化。

用法（cwd 主仓根）:
    blender -b --factory-startup --python _rigcheck/split_head_body.py -- <obj> <outdir> [--cut 0.78]
切面 = 高度分数 cut（up 轴自动判）；切面上方 = 头件；下方 = 身体件；切面补洞封口。
产出 head_part.obj / body_part.obj / cut_stats.json。
"""
import sys, os, json, math

argv = sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else []
if len(argv) < 2:
    print("usage: -- <obj> <outdir> [--cut 0.78]"); sys.exit(2)
OBJ, OUTDIR = os.path.abspath(argv[0]), os.path.abspath(argv[1])
CUT = float(argv[argv.index("--cut")+1]) if "--cut" in argv else 0.78
os.makedirs(OUTDIR, exist_ok=True)

import bpy
import bmesh
import mathutils

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=OBJ)
mn = mathutils.Vector((1e9,)*3); mx = mathutils.Vector((-1e9,)*3)
for o in [x for x in bpy.context.scene.objects if x.type == 'MESH']:
    for v in o.data.vertices:
        w = o.matrix_world @ v.co
        for i in range(3):
            mn[i] = min(mn[i], w[i]); mx[i] = max(mx[i], w[i])
ext = [mx[i]-mn[i] for i in range(3)]
up = int(max(range(3), key=lambda i: ext[i])); H = ext[up]
z_cut = mn[up] + CUT*H
print("up", "XYZ"[up], "H", round(H, 4), "cut_at", round(z_cut, 4))


def build(name, keep_above):
    """导入原网格 → 按 z_cut 切开 → 补洞封口 → 返回对象"""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=OBJ)
    o = [x for x in bpy.context.scene.objects if x.type == 'MESH'][0]
    # 导入的 Y-up→Z-up 旋转在对象变换里，先烘进网格，否则切面平面与网格坐标系不一致
    bpy.context.view_layer.objects.active = o
    for x in bpy.context.scene.objects:
        x.select_set(False)
    o.select_set(True)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bm = bmesh.new(); bm.from_mesh(o.data)
    bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
    geom = list(bm.verts) + list(bm.edges) + list(bm.faces)
    bmesh.ops.bisect_plane(bm, geom=geom, plane_co=(0, 0, z_cut), plane_no=(0, 0, 1),
                           clear_outer=(not keep_above), clear_inner=keep_above)
    # 只补切面开口；不要补眼窝/嘴等原开口，否则头件会被封成“恐怖面具”
    open_edges = [e for e in bm.edges if len(e.link_faces) == 1]
    cut_edges = [e for e in open_edges
                 if all(abs(v.co.z - z_cut) <= 1e-3 for v in e.verts)]
    if cut_edges:
        bmesh.ops.holes_fill(bm, edges=cut_edges, sides=0)
    bm.to_mesh(o.data); bm.free()
    o.name = name
    return o


def to_y_up(o):
    """网格绕 X 转 -90°：Blender 的 +Z(高度) → 导出 OBJ 里 +Y(高度)，保持仓库 Y-up 约定。"""
    bm = bmesh.new(); bm.from_mesh(o.data)
    mat = mathutils.Matrix.Rotation(math.radians(-90), 4, 'X')
    bmesh.ops.rotate(bm, verts=bm.verts, cent=(0, 0, 0), matrix=mat)
    bm.to_mesh(o.data); bm.free()


def export(o, path):
    # 清掉导入的 split normals，按平滑重算；否则头件渲染成分面硬边
    bpy.context.view_layer.objects.active = o
    for x in bpy.context.scene.objects: x.select_set(False)
    o.select_set(True)
    try:
        bpy.ops.object.shade_smooth()
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    except (AttributeError, RuntimeError):
        pass
    to_y_up(o)
    bpy.ops.wm.obj_export(filepath=path, export_selected_objects=True,
                          export_materials=True, forward_axis='NEGATIVE_Z', up_axis='Y')
    print("→", path)


def stats(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.wm.obj_import(filepath=path)
    o = [x for x in bpy.context.scene.objects if x.type == 'MESH'][0]
    bpy.context.view_layer.objects.active = o
    for x in bpy.context.scene.objects:
        x.select_set(False)
    o.select_set(True)
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bm = bmesh.new(); bm.from_mesh(o.data)
    bm.faces.ensure_lookup_table()
    seen = set(); comps = 0; area = 0.0
    for f in bm.faces:
        if f.index in seen:
            continue
        comps += 1; stack = [f]; seen.add(f.index)
        while stack:
            cur = stack.pop(); area += cur.calc_area()
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index); stack.append(nf)
    bm.free()
    return {"shells": comps, "area": round(area, 6),
            "verts": len(o.data.vertices), "faces": len(o.data.polygons)}


head = build("head_part", True)
head_path = os.path.join(OUTDIR, "head_part.obj")
export(head, head_path)
body = build("body_part", False)
body_path = os.path.join(OUTDIR, "body_part.obj")
export(body, body_path)

res = {"src": os.path.basename(OBJ), "cut_frac": CUT, "cut_at_blender_z": round(z_cut, 4),
       "head": stats(head_path), "body": stats(body_path)}
with open(os.path.join(OUTDIR, "cut_stats.json"), "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print(json.dumps(res, ensure_ascii=False))
