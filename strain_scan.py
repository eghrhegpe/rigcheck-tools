import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
import os
import sys
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from core.eval import vert_array  # noqa: E402  （唯一实现：core/eval.py）
# 全网格撕裂扫描：不设 band、不设门槛，直接用抬脚 40mm 的形变找最差边
# 目的：暴露探针口径（DEF-shin.{side}+DEF-foot.{side}>0.5）看不到的硬切阶梯
import bpy, sys, json, numpy as np
from mathutils import Matrix
a = sys.argv[sys.argv.index("--") + 1:]
SRC = a[0]; SIDE = a[1]; MM = float(a[2]) if len(a) > 2 else 40.0
MINL0 = float(a[3]) if len(a) > 3 else 2.0
bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda x: len(x.data.bones))
ob = max([o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)],
         key=lambda o: len(o.data.vertices))
names = [g.name for g in ob.vertex_groups]
gi = {n: i for i, n in enumerate(names)}
W = np.zeros((len(ob.data.vertices), len(names)))
for i, v in enumerate(ob.data.vertices):
    for g in v.groups: W[i, g.group] = g.weight
for n in ("thigh_parent.L", "thigh_parent.R"):
    if arm.pose.bones.get(n): arm.pose.bones[n]["IK_FK"] = 0.0
for pb in arm.pose.bones: pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()

def snap(m):

    return vert_array(ob)   # 唯一实现：core/eval.py


R = snap(ob)
pbik = arm.pose.bones.get("foot_ik.%s" % SIDE)
if pbik is None:
    print("STRAIN " + json.dumps({"file": bpy.data.filepath.split("/")[-1], "err": "NO_IK"})); raise SystemExit
pbik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ pbik.matrix
bpy.context.view_layer.update()
C = snap(ob)
me = ob.data; e = np.array([list(ed.vertices) for ed in me.edges])
l0 = np.linalg.norm(R[e[:, 0]] - R[e[:, 1]], axis=1) * 1000
l1 = np.linalg.norm(C[e[:, 0]] - C[e[:, 1]], axis=1) * 1000
inc = l1 - l0
ok = l0 >= MINL0
kn = arm.data.bones.get("ORG-shin.%s" % SIDE) or arm.data.bones.get("DEF-shin.%s" % SIDE)
knee = (arm.matrix_world @ kn.head_local).z * 1000
shf = W[:, gi.get("DEF-shin.%s" % SIDE, 0)] + W[:, gi.get("DEF-foot.%s" % SIDE, 0)]
band = (shf > 0.5)[e[:, 0]] & (shf > 0.5)[e[:, 1]] & (R[e[:, 0], 2] * 1000 < knee - 30) & (R[e[:, 1], 2] * 1000 < knee - 30)
idx = np.where(ok)[0]
top = idx[np.argsort(-inc[idx])][:3]

def comp(v):
    return ",".join("%s%.2f" % (names[g.group].replace("DEF-", ""), g.weight) for g in ob.data.vertices[v].groups if g.weight > 0.05)

out = {"file": bpy.data.filepath.split("/")[-1], "side": SIDE,
       "all_max": round(float(inc.max()), 2),
       "calc_max": round(float(inc[ok].max()), 2),
       "calc_p99": round(float(np.percentile(inc[ok], 99)), 2),
       "band_max": round(float(inc[band & ok].max()) if (band & ok).any() else 0.0, 2),
       "over5": int((inc[ok] > 5).sum()), "over2": int((inc[ok] > 2).sum()),
       "hidden": round(float(inc[ok & ~band].max()) if (ok & ~band).any() else 0.0, 2),
       "tops": [{"inc": round(float(inc[i]), 2), "l0": round(float(l0[i]), 1),
                 "z": round(float((R[e[i, 0], 2] + R[e[i, 1], 2]) / 2 * 1000), 0),
                 "inband": bool(band[i]), "A": comp(e[i, 0]), "B": comp(e[i, 1])} for i in top]}
print("STRAIN " + json.dumps(out, ensure_ascii=False))
