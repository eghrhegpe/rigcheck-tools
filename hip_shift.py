"""把 DEF-thigh.L/R 的骨头沿 X（前后）平移，尾端（膝）不动。
用途：圆拟合量到 thigh 骨比腿截面圆心靠后 9–17mm，试一版前移看变形是否更好。
用法：blender -b --factory-startup -P hip_shift.py -- <in> <out> <dx_m>
"""
import bpy, sys, json
a = sys.argv[sys.argv.index("--") + 1:]
src, dst, dx = a[0], a[1], float(a[2])
bpy.ops.wm.open_mainfile(filepath=src)
arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode='EDIT')
for nm in ("DEF-thigh.L", "DEF-thigh.R"):
    eb = arm.data.edit_bones[nm]
    h = eb.head.copy()
    eb.head = (h.x + dx, h.y, h.z)
bpy.ops.object.mode_set(mode='OBJECT')
bpy.context.view_layer.update()
print("HIPSHIFT", json.dumps({"dx": dx,
      "L": [round(v, 4) for v in arm.data.bones["DEF-thigh.L"].head_local]}))
bpy.ops.wm.save_as_mainfile(filepath=dst)
