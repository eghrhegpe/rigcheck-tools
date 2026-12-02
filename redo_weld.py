# -*- coding: utf-8 -*-
"""redo_weld.py — 生成件焊接清理公共版（docs/120 同构链第 1 步）

各资产 .work/tripo_redo 里 weld_clean.py 的公共收敛：
join 多件 → 删零面积面/零长度边/松散点 → N 焊接 → 法线一致 → 出 OBJ/blend。

纪律（docs/117、600/400 系列）：
  - 有权重的资产禁止走本脚本（AGENTS「先焊」只管未绑生成件）；
  - 编辑模式算子前必须 select_all，remove_doubles 空选择静默空跑（117 坑5）；
  - 焊接后顶点数/面数会缩，后续 stageB/绑定链全部以焊接件为准。

跑法：
  blender -b --factory-startup --python _rigcheck/redo_weld.py -- \
      <in.obj 或 in.glb> <out_dir> [--blend-out 焊接件.blend] [--name 资产名]
"""
import sys, os, bpy
import addon_utils

W = sys.argv[sys.argv.index("--") + 1:]
IN, OUTDIR = os.path.abspath(W[0]), os.path.abspath(W[1])
rest = W[2:]
BLEND_OUT = rest[rest.index("--blend-out") + 1] if "--blend-out" in rest else os.path.join(OUTDIR, "welded.blend")
BLEND_OUT = os.path.abspath(BLEND_OUT)
NAME = rest[rest.index("--name") + 1] if "--name" in rest else os.path.basename(os.path.splitext(os.path.basename(IN))[0])

bpy.ops.wm.read_factory_settings(use_empty=True)
if IN.endswith((".blend",)):
    # 焊接件可能来自 stageA blend（已摆位 metarig 同件）
    bpy.ops.wm.open_mainfile(filepath=IN)
else:
    addon_utils.enable("io_scene_gltf", default_set=True)
    if IN.endswith((".obj",)):
        bpy.ops.wm.obj_import(filepath=IN)
    else:
        bpy.ops.import_scene.gltf(filepath=IN)

mesh = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons)]
# 110 坑：glTF 导入会带一个「不在任何 scene、但留在 bpy.data」的 42v/80f Icosphere，
# 对它 select_set 静默失败 → join 只警告、65 行 poll 直接崩。按视图层过滤，active 取最大件。
in_layer = [o for o in mesh if o.name in bpy.context.view_layer.objects]
skipped = len(mesh) - len(in_layer)
mesh = sorted(in_layer, key=lambda o: len(o.data.polygons), reverse=True)
if not mesh:
    print("WELD|NO_MESH"); sys.exit(1)
print("WELD|in objects=%d verts=%d faces=%d skipped_out_of_layer=%d" % (
    len(mesh), sum(len(m.data.vertices) for m in mesh), sum(len(m.data.polygons) for m in mesh), skipped))

bpy.ops.object.select_all(action="DESELECT")
for m in mesh:
    m.select_set(True)
bpy.context.view_layer.objects.active = mesh[0]
if len(mesh) > 1:
    bpy.ops.object.join()
me = bpy.context.active_object
me.name = NAME + "_Body"
if me.data:
    me.data.name = NAME + "_Body"

# 删零面积面 + 孤立面 + 焊接 + 法线
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.delete_loose()
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.remove_doubles(threshold=0.0001)  # 0.1 mm（117 链默认）
bpy.ops.mesh.normals_make_consistent(inside=False)
bpy.ops.object.mode_set(mode="OBJECT")
v, f = len(me.data.vertices), len(me.data.polygons)
print("WELD|after verts=%d faces=%d" % (v, f))

bpy.ops.object.material_slot_remove_unused()
print("WELD|materials=%d" % len(me.material_slots))
os.makedirs(OUTDIR, exist_ok=True)
bpy.ops.wm.obj_export(filepath=os.path.join(OUTDIR, NAME + "_welded.obj"), export_materials=True)
bpy.ops.wm.save_as_mainfile(filepath=BLEND_OUT)
print("WELD|out %s + %s" % (NAME + "_welded.obj", BLEND_OUT))
