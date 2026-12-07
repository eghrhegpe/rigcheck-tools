"""长发贴体度（只读）：rest 下头发离身体有多近——G7 爱不爱红，先看这个。

为什么要（2026-12-07）：芦花的三红（G2 / G6 hair / G7）在权重层面互相矛盾：
长发 rest 就贴着身体，让它跟身体走就在抬臂时被拉开（G6），让它不跟就穿进去（G7）。
实测芦花长发到非发件 mean 22.5 mm、5.6% 顶点 <5 mm；已交付的 ver3h 是 56–83 mm。

用法：blender -b <blend> -P hair_touch_probe.py -- [--near 0.005]
"""
import bpy, sys
import numpy as np
from mathutils import kdtree

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def g(n, d):
    return argv[argv.index(n) + 1] if n in argv else d
NEAR = float(g("--near", "0.005"))

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda x: sum(len(m.data.vertices) for m in bpy.data.objects
                            if m.type == "MESH" and any(mm.type == "ARMATURE" and mm.object is x
                                                        for mm in m.modifiers)))
meshes = [o for o in bpy.data.objects if o.type == "MESH"
          and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)]
hair = [o for o in meshes if "hair" in o.name]
others = [o for o in meshes if "hair" not in o.name]

kd = kdtree.KDTree(sum(len(o.data.vertices) for o in others))
i = 0
for o in others:
    for v in o.data.vertices:
        kd.insert(o.matrix_world @ v.co, i)
        i += 1
kd.balance()

print("[touch] 长发件 %d｜近邻阈值 %.0fmm" % (len(hair), NEAR * 1000))
for ho in hair:
    ds = [kd.find(ho.matrix_world @ v.co)[2] for v in ho.data.vertices]
    a = np.array(ds)
    print("  %-18s n=%5d｜均值 %5.1fmm｜最近 %5.1fmm｜<%.0fmm 占 %4.1f%%"
          % (ho.name, len(ds), 1000 * a.mean(), 1000 * a.min(), NEAR * 1000,
             100.0 * (a < NEAR).mean()))
if not hair:
    print("[touch] 无 hair 类件 → SKIP")
if hair:
    all_d = np.array([kd.find(ho.matrix_world @ v.co)[2] for ho in hair for v in ho.data.vertices])
    print("[touch] 合计 均值 %.1fmm｜<%.0fmm %.1f%%"
          % (1000 * all_d.mean(), NEAR * 1000, 100.0 * (all_d < NEAR).mean()))
