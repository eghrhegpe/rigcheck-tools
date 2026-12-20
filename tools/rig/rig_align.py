"""rig_align.py — 骨架朝向拟合：在 4 个 Z 旋 × 2 个镜像里按远端手链 A0 总和选最优（§二十.134）。

只读评估，不改数据；加 --apply <out.blend> 才写出摆正后的件。
用法: blender -b -P _rigcheck/tools/rig/rig_align.py -- <in.blend> [--apply <out.blend>]
"""
import bpy, sys, os, math
from mathutils import Vector, Matrix

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
from core.cli import payload as _argv  # noqa: E402
from core.geom import bone_A0

A = _argv()
SRC = A[0]
OUT = A[A.index("--apply") + 1] if "--apply" in A else None
FING = "DEF-f_"

bpy.ops.wm.open_mainfile(filepath=SRC)
arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
meshes = [o for o in bpy.data.objects if o.type == "MESH"]
if not arms or not meshes:
    print("AL skip：无骨架或无网格"); sys.exit(0)
rig = max(arms, key=lambda r: len(r.data.bones))
mesh = max(meshes, key=lambda m: len(m.data.vertices))
co = [mesh.matrix_world @ v.co for v in mesh.data.vertices]
mw = rig.matrix_world
origin = rig.location.copy()

chain = [b.name for b in rig.data.bones
         if b.name in ("DEF-hand.L", "DEF-hand.R") or b.name.startswith(FING)]
segs = {}
for bn in chain:
    b = rig.data.bones[bn]
    segs[bn] = (mw @ b.head_local, mw @ b.tail_local)


def score(T, mirror):
    tot = 0
    for h, t in segs.values():
        hh, tt = h.copy(), t.copy()
        if mirror:
            hh.x, tt.x = -hh.x, -tt.x
        hh = T @ hh; tt = T @ tt
        tot += bone_A0(co, hh, tt)
    return tot


rows = []
for k in (0, 90, 180, 270):
    R = Matrix.Rotation(math.radians(k), 4, 'Z')
    for mirror in (False, True):
        rows.append((score(R, mirror), k, mirror))
rows.sort(reverse=True)
print("AL file=%s mesh=%s(%d) chain=%d" % (os.path.basename(SRC), mesh.name, len(co), len(chain)))
for s, k, m in rows:
    print("AL   z=%3d mirror=%-5s A0sum=%6d" % (k, m, s))
best, k, m = rows[0]
second = rows[1][0]
print("AL BEST z=%d mirror=%s A0sum=%d  margin=%.1fx" % (k, m, best, best / max(second, 1)))

if OUT:
    # 最佳候选是作用在骨架世界坐标上的变换：先镜像 X（若选中），再绕 Z 旋 k；
    # 只摆骨架，网格保持原位（评分时顶点 co 就是固定的参照）。
    R = Matrix.Rotation(math.radians(k), 4, 'Z')
    S = Matrix.Diagonal((-1.0, 1.0, 1.0, 1.0))
    M = R @ S if m else R
    rig.matrix_world = M @ rig.matrix_world
    bpy.context.view_layer.update()
    bpy.ops.wm.save_as_mainfile(filepath=bpy.path.abspath(OUT), copy=True)
    print("AL APPLIED out=%s z=%d mirror=%s" % (OUT, k, m))
