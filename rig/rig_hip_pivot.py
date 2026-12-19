"""bone_hip_pivot.py — 把 DEF-thigh.L/R 的骨头（髋关节）上下移到指定 z，尾端（膝）不动。
用于验证髋枢轴高度是否放错：只改关节位置，不动几何与权重（权重随后由 crotch_fan 重算）。"""
import bpy, sys, json, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
<<<<<<<< HEAD:rig/rig_hip_pivot.py
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
========
>>>>>>>> c6400d14 (chore(layout): 迁入 rig/bone/ik/hand 批 15 个骨架与绑定工具):bone/bone_hip_pivot.py
from core.cli import payload as _argv  # noqa: E402
from core.bone_edit import edit_bone_heads  # noqa: E402
a = _argv()
src, dst, znew = a[0], a[1], float(a[2])
bpy.ops.wm.open_mainfile(filepath=src)
arm = next(o for o in bpy.data.objects if o.type == 'ARMATURE')
edit_bone_heads(arm, ("DEF-thigh.L", "DEF-thigh.R"), lambda h: (h.x, h.y, znew))
print("HIPPIVOT", json.dumps({"z": znew,
      "L": [round(v, 4) for v in arm.data.bones["DEF-thigh.L"].head_local],
      "R": [round(v, 4) for v in arm.data.bones["DEF-thigh.R"].head_local]}))
bpy.ops.wm.save_as_mainfile(filepath=dst)
