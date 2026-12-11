"""临时导出：<blend> → <out.glb>（选最多骨的骨架 + 其子网格，清姿势、解隐藏）。"""
import bpy, os, sys
argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUT = argv[0], argv[1]
bpy.ops.wm.open_mainfile(filepath=SRC)
arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
arm = max(arms, key=lambda a: len(a.data.bones)) if arms else None
if arm is None:
    print("NO_ARM"); sys.exit(1)
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False); o.hide_viewport = False
arm.data.pose_position = 'POSE'
for pb in arm.pose.bones:
    pb.rotation_mode = 'QUATERNION'; pb.rotation_quaternion = (1, 0, 0, 0)
    pb.location = (0, 0, 0); pb.scale = (1, 1, 1)
bpy.context.view_layer.update()
for o in list(bpy.data.objects):
    if o.type in ('LIGHT', 'CAMERA'): bpy.data.objects.remove(o, do_unlink=True)
bpy.ops.object.select_all(action='DESELECT')
for m in meshes: m.select_set(True)
arm.select_set(True); bpy.context.view_layer.objects.active = arm
bpy.ops.export_scene.gltf(filepath=OUT, export_format='GLB', use_selection=True,
                          export_skins=True, export_apply=False, export_animations=False)
print("EXPORTED", OUT, len(meshes), len(arm.data.bones))
