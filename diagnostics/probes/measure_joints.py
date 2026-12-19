# 摘自 rigcheck-binding/千恋万花-常陆茉子/绑定过程石山/rig_v4/measure_joints.py（绑定区清空，2026-12-10 抽入工具仓）
"""measure_joints.py — 焊接导入 + 从顶点分布反推关节位置（无输出文件，只打印读数）

跑法（cwd = 资产根）：
  blender -b --factory-startup -P 千恋万花-常陆茉子\\.work\\rig_v4\\measure_joints.py -- --in <obj>

为什么先量再摆：docs/matsuri_rigify_trial_2026-11-27.md 三版对照的结论是
「metarig 越贴合实际关节，骨热权重越准」，逐骨摆位是唯一有效变量。
本件高 1.0m（旧 v3 是 1.19m），旧沙箱脚本里的绝对坐标全部作废，必须重测。
"""
import bpy
import os
import sys
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import GATE_HEIGHT_RATIO  # noqa: E402  （gate 线唯一来源，别再各写 0.009）

argv = _argv()
IN = argv[argv.index("--in") + 1] if "--in" in argv else None
WELD = 0.0001

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=IN)
obj = bpy.context.selected_objects[0]
print(f"[import] {obj.name} verts={len(obj.data.vertices)} polys={len(obj.data.polygons)}")

# ---- 焊接（按距离合并 0.1mm），只动未绑的生成件 ----
bpy.ops.object.select_all(action="DESELECT")
obj.select_set(True)
bpy.context.view_layer.objects.active = obj
before = len(obj.data.vertices)
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.remove_doubles(threshold=WELD)
bpy.ops.mesh.select_all(action="SELECT")
try:
    bpy.ops.mesh.normals_make_consistent(inside=False)
except Exception as e:
    print(f"[normals] skipped: {e}")
bpy.ops.object.mode_set(mode="OBJECT")
print(f"[weld] verts {before} -> {len(obj.data.vertices)}")

# ---- 转正：实测 (x,y,z)=(前后0.24, 高1.0, 左右0.61)，需 (x,y,z)->(z,x,y) 即 Rx90+Rz90 ----
import math
obj.rotation_euler = (math.radians(90), 0, math.radians(90))
bpy.context.view_layer.objects.active = obj
bpy.ops.object.select_all(action="DESELECT")
obj.select_set(True)
bpy.ops.object.transform_apply(rotation=True)

me = obj.data
# 世界坐标（新件未变换，直接读顶点）
vs = [v.co for v in me.vertices]
xs = [c.x for c in vs]; ys = [c.y for c in vs]; zs = [c.z for c in vs]
print(f"[bbox] x[{min(xs):.3f},{max(xs):.3f}] y[{min(ys):.3f},{max(ys):.3f}] z[{min(zs):.3f},{max(zs):.3f}]")
H = max(zs) - min(zs)
print(f"[height] {H:.4f} m   gate = {H*GATE_HEIGHT_RATIO*1000:.2f} mm")

def band_stats(z0, z1, label):
    sel = [c for c in vs if z0 <= c.z < z1]
    if not sel:
        print(f"[{label}] EMPTY band z[{z0:.3f},{z1:.3f})")
        return
    bx = [c.x for c in sel]; by = [c.y for c in sel]
    print(f"[{label}] n={len(sel)} x[{min(bx):.3f},{max(bx):.3f}] "
          f"y[{min(by):.3f},{max(by):.3f}] mean_x={sum(bx)/len(bx):+.4f}")

# 身高归一的相对带（新件 1.0m，z 顶=1.0 附近）
zmin, zmax = min(zs), max(zs)
def zrel(f):  # f: 0=脚底 1=头顶
    return zmin + f * (zmax - zmin)

print("--- 轮廓：逐带左右边缘（找肩/肘/腕/髋/膝/踝） ---")
for f in [0.02, 0.10, 0.20, 0.30, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65,
          0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 0.99]:
    z = zrel(f)
    band_stats(z - 0.01, z + 0.01, f"band f={f:.2f} z={z:.3f}")

print("--- 手臂伸展：高带里离体轴最远的点（腕/指尖候选） ---")
for f in [0.55, 0.60, 0.65, 0.70, 0.75, 0.80]:
    z = zrel(f)
    sel = [c for c in vs if z - 0.015 <= c.z < z + 0.015 and abs(c.x) > 0.13]
    if sel:
        far = max(sel, key=lambda c: abs(c.x))
        print(f"[arm f={f:.2f}] n={len(sel)} farthest x={far.x:+.3f} y={far.y:+.3f} z={far.z:.3f}")

print("--- 腿分离：低带里 x 符号分组的中心（腿骨轴候选） ---")
for f in [0.35, 0.45, 0.50, 0.55, 0.60]:
    z = zrel(f)
    sel = [c for c in vs if z - 0.01 <= c.z < z + 0.01 and abs(c.x) < 0.12]
    L = [c for c in sel if c.x < -0.01]; R = [c for c in sel if c.x > 0.01]
    if L and R:
        lx = sum(c.x for c in L)/len(L); rx = sum(c.x for c in R)/len(R)
        print(f"[leg f={f:.2f} z={z:.3f}] L_cx={lx:+.4f} R_cx={rx:+.4f} n={len(L)}/{len(R)}")
