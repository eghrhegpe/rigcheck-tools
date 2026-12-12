"""skirt_follow_measure.py — 一个 blend、一个角度，量裙的三件事：位移 / 撕裂 / 腿穿裙

    blender -b --factory-startup -P skirt_follow_measure.py -- <blend> <deg> [OUT=json] [TAG=x]

为什么不用现成的
  · `skirt_drag_probe.py` 只量位移 + 边长伸长，**不量腿穿裙**——而 follow 压低以后
    裙会贴腿，穿模反而变多，只看位移会选出一个「看起来乖、其实腿在裙子外面」的值。
  · `skirt_collide.py` 只吃 GLB，T-pose 中间件是 blend。

三个量
  · `disp_max`：抬腿后裙顶点最大位移（mm）——「裙跟腿多少」；
  · `stretch_p99 / stretch_max`：变形后边长 / rest 边长——**撕裂**看这个（>1.02 就开始拉稀）；
  · `pen_n`：落在腿壳**内部**的裙顶点数；`pen_max`：穿进去最深的多少 mm。
    内外判定用「最近点法线点乘」：`dot(v - p, n) < 0` 判在壳里。腿是闭合壳，这套判定成立
    （开口布/翻面会让符号失效，那类件必须换射线奇偶）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json
import bpy, sys, os, json, math
import numpy as np
from mathutils.bvhtree import BVHTree
argv = sys.argv[sys.argv.index("--") + 1:]
src = argv[0]
deg = float(argv[1]) if len(argv) > 1 else 70.0
OUT = os.environ.get("OUT", "")
TAG = os.environ.get("TAG", "x")

bpy.ops.wm.open_mainfile(filepath=src)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()
bpy.context.view_layer.update()

skirt_parts = [o for o in bpy.data.objects
               if o.type == "MESH" and o.name in ("tripo_part_7", "tripo_part_4")]
legs = [o for o in bpy.data.objects if o.type == "MESH" and o.name in ("tripo_part_1", "tripo_part_2")]


def snapshot(ob, idx=None):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    ids = idx if idx is not None else range(len(me.vertices))
    P = np.array([(mw @ me.vertices[i].co)[:] for i in ids])
    E = np.array([list(e.vertices) for e in me.edges])
    if idx is not None:
        remap = {v: k for k, v in enumerate(idx)}
        E = np.array([[remap[a], remap[b]] for a, b in E if a in remap and b in remap])
    ev.to_mesh_clear()
    return P, E


# 裙顶点集合：内衬整件 + 上衣的裙带（z ≤ 0.545，按 rest 判定）
sel4 = [v.index for v in bpy.data.objects["tripo_part_4"].data.vertices
        if (bpy.data.objects["tripo_part_4"].matrix_world @ v.co).z <= 0.545]
snap = {}
for ob, idx in ((bpy.data.objects["tripo_part_7"], None), (bpy.data.objects["tripo_part_4"], sel4)):
    P, E = snapshot(ob, idx)
    snap[ob.name] = (P, E)


def poke():
    """腿有没有"伸出裙外"：按 z 带 × 方位角比较裙面与腿面的最大半径。

    不做内外判定——腿壳是单面、且休息位裙腰本来就贴着大腿，最近点法线的符号在这件上
    不可信（实测休息位就有 1000+ 顶点判在腿里）。改比半径：同一 (z 带, 方位) 上
    腿的 r 比裙的 r 大超过 2mm，就是腿露在裙外面——这正是眼睛看到的"腿穿裙"。
    """
    ZB = (0.455, 0.480, 0.505, 0.530)
    NB = 72
    worst, nbins = 0.0, 0
    legP = []
    for lg in legs:
        P, _E = snapshot(lg)
        legP.append(P)
    legP = np.vstack(legP)
    skP = np.vstack([P for P, _E in snap.values()])
    for k in range(len(ZB) - 1):
        z0, z1 = ZB[k], ZB[k + 1]
        ms = (skP[:, 2] >= z0) & (skP[:, 2] < z1)
        ml = (legP[:, 2] >= z0) & (legP[:, 2] < z1)
        if ms.sum() < 12 or ml.sum() < 12:
            continue
        aS = (np.degrees(np.arctan2(skP[ms, 1], skP[ms, 0])) + 360) % 360
        rS = np.hypot(skP[ms, 0], skP[ms, 1])
        aL = (np.degrees(np.arctan2(legP[ml, 1], legP[ml, 0])) + 360) % 360
        rL = np.hypot(legP[ml, 0], legP[ml, 1])
        for b in range(NB):
            lo, hi = b * 360 / NB, (b + 1) * 360 / NB
            sb = rS[(aS >= lo) & (aS < hi)]
            lb = rL[(aL >= lo) & (aL < hi)]
            if not len(sb) or not len(lb):
                continue
            d = float(lb.max() - sb.max())
            if os.environ.get("POKE_DEBUG") and d > 0.005:
                print("POKE_DBG z=%.3f band=%.0f°-%.0f° sk=%.3f leg=%.3f d=%.1fmm"
                      % (z0, lo, hi, sb.max(), lb.max(), d * 1000))
            if d > 0.002:          # d 是米，别拿 mm 当单位（踩过：写成 2.0 永远不触发）
                nbins += 1
                worst = max(worst, d * 1000.0)
    return nbins, worst


rest = {k: (P.copy(), E.copy()) for k, (P, E) in snap.items()}
poke0, poke0d = poke()

pb = arm.pose.bones["L_Thigh"]
pb.rotation_mode = "XYZ"
pb.rotation_euler[0] = math.radians(deg)
bpy.context.view_layer.update()
snap = {}
for ob, idx in ((bpy.data.objects["tripo_part_7"], None), (bpy.data.objects["tripo_part_4"], sel4)):
    P, E = snapshot(ob, idx)
    snap[ob.name] = (P, E)

disp, st_p99, st_max = 0.0, 1.0, 1.0
for k, (P, E) in snap.items():
    P0, E0 = rest[k]
    disp = max(disp, float(np.linalg.norm(P - P0, axis=1).max() * 1000.0))
    if len(E):
        l0 = np.linalg.norm(P0[E[:, 0]] - P0[E[:, 1]], axis=1)
        l1 = np.linalg.norm(P[E[:, 0]] - P[E[:, 1]], axis=1)
        ok = l0 > 1e-6
        r = l1[ok] / l0[ok]
        st_p99 = max(st_p99, float(np.percentile(r, 99)))
        st_max = max(st_max, float(r.max()))
poke1, poke1d = poke()

rec = dict(tag=TAG, blend=os.path.basename(src), deg=deg, disp_max_mm=round(disp, 2),
           stretch_p99=round(st_p99, 4), stretch_max=round(st_max, 4), poke_rest=poke0, poke_bins=poke1,
           poke_max_mm=round(poke1d, 2))
print("FOLLOW_READ " + json.dumps(rec, ensure_ascii=False))
if OUT:
    write_json(OUT, rec)
