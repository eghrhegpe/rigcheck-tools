"""leg_proportion v2：量控制层腿骨长度、髋高、体内腿占比，判「40mm 抬脚」的可达裕度。

优先用控制骨（Rigify 的 thigh.L / shin.L / foot.L，全骨长），DEF 骨只作兜底（DEF 骨是分段镜像，长度不等于解剖段）。
可达裕度 = (L1+L2) - 静止髋踝距；裕度 < 目标抬升即超程。
"""
import json
import sys

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]
OUT = argv[1] if len(argv) > 1 else None
TARGET = 40.0
bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
sc = arm.matrix_world.to_scale().z
meshes = [o for o in bpy.data.objects if o.type == 'MESH']

def pick(names):
    for n in names:
        b = arm.data.bones.get(n)
        if b is not None:
            return b
    return None

JP = {"L": "左", "R": "右"}
res = {"file": SRC.split("/")[-1], "bones": len(arm.data.bones), "arm_scale": round(sc, 4)}
for side in ("L", "R"):
    th = pick([f"thigh.{side}", f"ORG-thigh.{side}", f"{JP[side]}足"])
    sh = pick([f"shin.{side}", f"ORG-shin.{side}", f"{JP[side]}ひざ"])
    ft = pick([f"foot.{side}", f"ORG-foot.{side}", f"{JP[side]}足首"])
    if not (th and sh):
        continue
    L1 = (th.tail_local - th.head_local).length * sc * 1000
    L2 = (sh.tail_local - sh.head_local).length * sc * 1000
    hip = (arm.matrix_world @ th.head_local).z * 1000
    knee = (arm.matrix_world @ sh.head_local).z * 1000
    ankle = (arm.matrix_world @ sh.tail_local).z * 1000
    rest = hip - ankle
    res[side] = {"used": [th.name, sh.name, ft.name if ft else None],
                 "thigh_mm": round(L1, 1), "shin_mm": round(L2, 1),
                 "sum_mm": round(L1 + L2, 1), "hip_z_mm": round(hip, 1),
                 "knee_z_mm": round(knee, 1), "ankle_z_mm": round(ankle, 1),
                 "rest_hip_ankle_mm": round(rest, 1),
                 "slack_mm": round((L1 + L2) - rest, 1),
                 "margin_to_target_mm": round((L1 + L2) - rest - TARGET, 1)}
if res.get("L"):
    top = max((arm.matrix_world @ v.co).z for m in meshes for v in m.data.vertices) * 1000
    res["model_top_mm"] = round(top, 1)
    res["hip_over_height"] = round(res["L"]["hip_z_mm"] / top, 4)
    res["leg_over_height"] = round(res["L"]["sum_mm"] / top, 4)
print("LEGP", json.dumps(res, ensure_ascii=False))
if OUT:
    open(OUT, "w").write(json.dumps(res, ensure_ascii=False, indent=1))
