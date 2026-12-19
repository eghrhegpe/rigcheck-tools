"""bone_hip_shift.py — 把 DEF-thigh.L/R 的骨头沿 X（前后）平移，尾端（膝）不动。
用途：圆拟合量到 thigh 骨比腿截面圆心靠后 9–17mm，试一版前移看变形是否更好。
<<<<<<<< HEAD:rig/rig_hip_shift.py
用法：blender -b --factory-startup -P rig/rig_hip_shift.py -- <in> <out> <dx_m>
"""
import bpy, sys, json, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
========
用法：blender -b --factory-startup -P bone/bone_hip_shift.py -- <in> <out> <dx_m>
"""
import bpy, sys, json, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
>>>>>>>> c6400d14 (chore(layout): 迁入 rig/bone/ik/hand 批 15 个骨架与绑定工具):bone/bone_hip_shift.py
from core.cli import payload as _argv  # noqa: E402
from core.bone_edit import edit_bone_heads  # noqa: E402
a = _argv()
src, dst, dx = a[0], a[1], float(a[2])
bpy.ops.wm.open_mainfile(filepath=src)
arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
edit_bone_heads(arm, ("DEF-thigh.L", "DEF-thigh.R"), lambda h: (h.x + dx, h.y, h.z))
print("HIPSHIFT", json.dumps({"dx": dx,
      "L": [round(v, 4) for v in arm.data.bones["DEF-thigh.L"].head_local]}))
bpy.ops.wm.save_as_mainfile(filepath=dst)
