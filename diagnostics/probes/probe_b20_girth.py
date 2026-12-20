"""probe_b20_girth — 批20：把 body_metrics 的围长数学搬进 core.proportions 后逐位对数。

Blender 起：-b --factory-startup -P probe_b20_girth.py
① 旧体（git show HEAD:body_metrics.py）与新 core.proportions.section_girth 在 4 类载体上
   逐 z 比：椭圆壳 / 多壳（袖口碎片探出半径）/ 稀疏环（箱数不足须 None）/ 带世界变换的件。
② 顺带把「2π·max(r) 圆近似」与「凸包周长」的差量量出来，给 proportion_rings 换尺提供数。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402

import ast
import math
import os
import subprocess
import sys

import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from core.proportions import section_girth, section_poly, hull_perim  # noqa: E402


def old_module():
    s = run_capture(["git", "show", "HEAD:body_metrics.py"], check=True, cwd=HERE).stdout
    g = {"bpy": bpy, "math": math, "Vector": Vector, "__name__": "old_bm"}
    t = ast.parse(s)
    # 只要函数与常量，不要 main 的执行体
    body = [n for n in t.body if isinstance(n, (ast.FunctionDef, ast.ClassDef,
                                                 ast.Import, ast.ImportFrom, ast.Assign))]
    exec(compile(ast.Module(body=body, type_ignores=[]), "old_bm", "exec"), g)
    return g


def obj_from(verts, faces=None, name="synth", loc=(0, 0, 0), rot=(0, 0, 0)):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces or [])
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(ob)
    ob.location = loc
    ob.rotation_euler = rot
    bpy.context.view_layer.update()
    return ob


def ellipse_shell(a=0.15, b=0.10, n=180, zs=(0.0, 1.0)):
    verts = []
    for z in zs:
        for i in range(n):
            t = 2 * math.pi * i / n
            verts.append((a * math.cos(t), b * math.sin(t), z))
    rng = range(n)
    faces = [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in rng]
    return verts, faces


def with_fragments(verts, faces, n_frag=6, seed=3):
    """加几片"袖口/裙檐"碎片：半径明显大于躯干，制造多壳。"""
    import random
    random.seed(seed)
    out = list(verts)
    base = len(out)
    n = 180
    for k in range(n_frag):
        z = 0.2 + 0.1 * k
        for i in range(n // 6):
            t = 2 * math.pi * (i + k * 3) / (n // 6)
            r = 0.26 + 0.02 * k
            out.append((r * math.cos(t), r * math.sin(t), z))
    return out, list(faces)


def tube(a=0.15, b=0.10, n=90, rings=41):
    """真实一点的载体：41 圈 × 90 点，z∈[0,1] 每个高度都有顶点（不会整段 None）。"""
    verts = []
    for k in range(rings):
        z = k / float(rings - 1)
        for i in range(n):
            t = 2 * math.pi * i / n
            verts.append((a * math.cos(t), b * math.sin(t), z))
    faces = []
    for k in range(rings - 1):
        for i in range(n):
            j = (i + 1) % n
            faces.append((k * n + i, k * n + j, (k + 1) * n + j, (k + 1) * n + i))
    return verts, faces


def sparse_ring(n=12, a=0.15, b=0.10, z=0.5):
    return [(a * math.cos(2 * math.pi * i / n), b * math.sin(2 * math.pi * i / n), z)
            for i in range(n)], []


def sweep(ob, z0=0.15, z1=0.85, step=0.01):
    idx = list(range(len(ob.data.vertices)))
    return [(round(z0 + k * step, 6),) for k in range(int((z1 - z0) / step) + 1)]


fail, n = [], 0


def chk(tag, ok, detail=""):
    global n
    n += 1
    if not ok:
        fail.append("%s %s" % (tag, detail))


old = old_module()
carriers = []

v, f = ellipse_shell(); carriers.append(("ellipse", obj_from(v, f, "ellipse")))
vt, ft = tube(); carriers.append(("tube", obj_from(vt, ft, "tube")))
vt2, ft2 = with_fragments(vt, ft); carriers.append(("tube+shells", obj_from(vt2, ft2, "tube_shells")))
carriers.append(("tube+moved", obj_from(vt, ft, "tube_moved", loc=(0.02, 0.01, 0.03),
                                        rot=(0, 0, 0.7))))
# 量具中心（模块常量 CENTER）不在件内：双方都必须给 None。旧实现也是这样，
# 属"口径本身就是全局轴心"的既有性质，不是本批引入的差异。
carriers.append(("tube+far", obj_from(vt, ft, "tube_far", loc=(0.11, -0.07, 0.03))))
v2, f2 = with_fragments(v, f); carriers.append(("multishell", obj_from(v2, f2, "multishell")))
carriers.append(("sparse", obj_from(*sparse_ring(), name="sparse")))
carriers.append(("moved", obj_from(v, f, "moved", loc=(0.11, -0.07, 0.03),
                                   rot=(0, 0, 0.7))))

rows = []
for tag, ob in carriers:
    idx = list(range(len(ob.data.vertices)))
    diff = 0.0
    both_none = 0
    for (z,) in sweep(ob):
        a = old["girth"](ob, idx, z)
        b = section_girth([ob.matrix_world @ vv.co for vv in ob.data.vertices], z,
                          center=(old["CENTER"].x, old["CENTER"].y))
        if a is None or b is None:
            chk("%s.none_agree@%.2f" % (tag, z), (a is None) == (b is None), "%r/%r" % (a, b))
            both_none += 1
            continue
        diff = max(diff, abs(a - b))
        chk("%s@%.2f" % (tag, z), abs(a - b) <= 1e-12, "%.3e" % (a - b))
        pa = old["girth_poly"](ob, idx, z)
        pb = section_poly([ob.matrix_world @ vv.co for vv in ob.data.vertices], z,
                          center=(old["CENTER"].x, old["CENTER"].y))
        chk("%s.poly@%.2f" % (tag, z),
            len(pa) == len(pb) and all(abs(x[0] - y[0]) <= 1e-12 and abs(x[1] - y[1]) <= 1e-12
                                       and abs(x[2] - y[2]) <= 1e-12 for x, y in zip(pa, pb)))
        if tag == "ellipse" and abs(z - 0.5) < 1e-9:
            rows.append(("girth", a))
    print("[%s] 顶点 %d  最大逐位差 %.3e  同时 None %d" % (tag, len(ob.data.vertices), diff, both_none))

# ③ 圆近似 vs 凸包周长（解析对照）
a, b = 0.15, 0.10
p_analytic = math.pi * (3 * (a + b) - math.sqrt((3 * a + b) * (a + 3 * b)))   # Ramanujan
p_hull = section_girth([((a * math.cos(2 * math.pi * i / 3600)),
                          (b * math.sin(2 * math.pi * i / 3600)), 0.5) for i in range(3600)], 0.5)
p_circle = 2 * math.pi * a           # proportion_rings 的 2π·max(r)
print("椭圆 a=%.3f b=%.3f 真周长 %.2f mm" % (a * 1000, b * 1000, p_analytic * 1000))
print("  凸包口径 %.2f mm  误差 %+.2f%%" % (p_hull * 1000, 100 * (p_hull / p_analytic - 1)))
print("  2π·max(r) %.2f mm  误差 %+.2f%%" % (p_circle * 1000, 100 * (p_circle / p_analytic - 1)))
chk("ellipse.hull_err", abs(p_hull / p_analytic - 1) < 0.02, "%.4f" % (p_hull / p_analytic - 1))
chk("ellipse.circle_err_big", p_circle / p_analytic - 1 > 0.10,
    "2π·max 高估 %.1f%%" % (100 * (p_circle / p_analytic - 1)))

print("FAILS %d / %d" % (len(fail), n))
for x in fail[:8]:
    print("  ", x)
print("RESULT", "PASS" if not fail else "FAIL")
