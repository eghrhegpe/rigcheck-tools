"""把 DEF-thigh.L/R 的骨头（髋关节）上下移到指定 z，尾端（膝）不动。
用于验证髋枢轴高度是否放错：只改关节位置，不动几何与权重（权重随后由 crotch_fan 重算）。"""
import bpy, sys, json
a = sys.argv[sys.argv.index("--") + 1:]
src, dst, znew = a[0], a[1], float(a[2])
bpy.ops.wm.open_mainfile(filepath=src)
arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
for nm in ("DEF-thigh.L", "DEF-thigh.R"):
    b = arm.data.edit_bones[nm]
    h = b.head.copy()
    b.head = (h.x, h.y, znew)
bpy.ops.object.mode_set(mode='OBJECT')
bpy.context.view_layer.update()
print("HIPPIVOT", json.dumps({"z": znew,
      "L": [round(v, 4) for v in arm.data.bones["DEF-thigh.L"].head_local],
      "R": [round(v, 4) for v in arm.data.bones["DEF-thigh.R"].head_local]}))
bpy.ops.wm.save_as_mainfile(filepath=dst)
