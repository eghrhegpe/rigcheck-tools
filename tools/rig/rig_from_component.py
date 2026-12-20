"""EXPERIMENT（手臂分件实验分支）—— 非通用建骨入口；通用入口见 run.py skelbuild / tools/rig/STANDARD.md。
按连通块分件 → 只在手臂件上建骨并量 reach（§二十.154）。

为什么要分件后量：整件网格里腋下/袖根布片天然离臂轴 100mm+，会把"衣服远"记成"骨坏"。
分件后口径才和 §二十.148 的丛雨那版（reach 4.5mm）可比。

分件判据（不靠名字，靠几何）：
  手臂件 = 竖直厚度 < 0.10H 且 横向延伸 > 0.35H 且 高度中心落在 0.60–0.95H
其余归"非手臂"，只记录不参与 reach。

用法: blender -b --factory-startup -P rig_from_component.py -- <in.obj> [--render <dir>] [--save <out.blend>]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core import topo
import bpy, sys, os, json
from core.geom import seg_dist  # noqa: E402
from mathutils import Vector
from collections import defaultdict

A = sys.argv[sys.argv.index("--") + 1:]
src = A[0]
rdir = A[A.index("--render") + 1] if "--render" in A else None
save = A[A.index("--save") + 1] if "--save" in A else None

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=src)
objs = [o for o in bpy.data.objects if o.type == "MESH"]
bpy.ops.object.select_all(action="SELECT")
bpy.context.view_layer.objects.active = objs[0]
if len(objs) > 1:
    bpy.ops.object.join()
o = [x for x in bpy.data.objects if x.type == "MESH"][0]
me = o.data
M = o.matrix_world
pts = [M @ v.co for v in me.vertices]
spans = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
up = max(range(3), key=lambda i: spans[i])
rest = [i for i in range(3) if i != up]
lat = max(rest, key=lambda i: spans[i])
H = spans[up]
lo = min(p[up] for p in pts)
clat = (max(p[lat] for p in pts) + min(p[lat] for p in pts)) / 2

uf = topo.UnionFind(len(me.vertices))
for e in me.edges:
    uf.union(e.vertices[0], e.vertices[1])
comps = defaultdict(list)
for i in range(len(me.vertices)):
    comps[uf.find(i)].append(i)

arm_comps, other = [], []
for root, vs in comps.items():
    ps = [pts[i] for i in vs]
    dmax = max(abs((p[lat] - clat) / H) for p in ps)
    vmin = min((p[up] - lo) / H for p in ps); vmax = max((p[up] - lo) / H for p in ps)
    vc = (vmin + vmax) / 2
    rec = dict(root=root, n=len(vs), dmax=round(dmax, 3), vmin=round(vmin, 3),
               vmax=round(vmax, 3), vthick=round(vmax - vmin, 3))
    if (vmax - vmin) < 0.10 and dmax > 0.35 and 0.60 <= vc <= 0.95:
        rec["side"] = "L" if (sum((pts[i][lat] - clat) for i in vs) / len(vs)) > 0 else "R"
        arm_comps.append((rec, vs))
    else:
        other.append(rec)

print("CMP components=%d  arm=%d  other=%d" % (len(comps), len(arm_comps), len(other)))
for rec, _ in arm_comps:
    print("CMP  ARM %s n=%d dmax=%.3f v=[%.3f,%.3f] thick=%.3f" % (
        rec["side"], rec["n"], rec["dmax"], rec["vmin"], rec["vmax"], rec["vthick"]))

report = dict(source=os.path.basename(src), H=round(H, 4), verts=len(pts),
              axes=dict(up="xyz"[up], lat="xyz"[lat]), components=len(comps), sides={})

rig_arm = bpy.data.armatures.new("DEF_Rig")
rig = bpy.data.objects.new("DEF_Rig", rig_arm)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")
bones = []
for rec, vs in arm_comps:
    side = rec["side"]; s = 1.0 if side == "L" else -1.0
    ps = [pts[i] for i in vs]
    d = sorted(abs((p[lat] - clat) / H) for p in ps)
    v = sorted((p[up] - lo) / H for p in ps)
    dmin, dmax = d[0], d[-1]
    vc = v[len(v) // 2]
    # 手臂截面厚度按 d 分箱（只在本件内）
    from collections import defaultdict as dd
    prof = dd(lambda: [0, 9.0, -9.0])
    for p in ps:
        ad = abs((p[lat] - clat) / H)
        b = round(ad / 0.005)
        e = prof[b]; e[0] += 1
        vv = (p[up] - lo) / H
        e[1] = min(e[1], vv); e[2] = max(e[2], vv)
    bins = sorted(prof)
    thick = {b: prof[b][2] - prof[b][1] for b in bins}
    hand_start = None
    for b in bins:
        if prof[b][0] >= 100 and all(prof.get(bb, [0, 0, 0])[0] >= 100 for bb in (b + 1, b + 2, b + 3)):
            hand_start = b * 0.005
            break
    wrist = (hand_start - 0.005) if hand_start else dmax * 0.82
    shoulder = dmin
    elbow = shoulder + (wrist - shoulder) * (17.5 / (17.5 + 15.2))
    # 臂轴回归
    sx = sy = sxx = sxy = 0.0; n = 0
    for p in ps:
        ad = abs((p[lat] - clat) / H)
        if ad < shoulder or ad > wrist:
            continue
        vv = (p[up] - lo) / H
        if abs(vv - vc) > 0.05:
            continue
        sx += ad; sy += vv; sxx += ad * ad; sxy += ad * vv; n += 1
    bfit = 0.0; afit = vc
    if n > 20 and abs(n * sxx - sx * sx) > 1e-12:
        bfit = (n * sxy - sx * sy) / (n * sxx - sx * sx)
        afit = (sy - bfit * sx) / n

    def P(dd_):
        p = Vector((0, 0, 0))
        p[lat] = clat + s * dd_ * H
        p[up] = lo + (afit + bfit * dd_) * H
        return p

    prev = None
    for nm, a, b in (("upper_arm", shoulder, elbow), ("forearm", elbow, wrist), ("hand", wrist, dmax)):
        eb = rig_arm.edit_bones.new("DEF-%s.%s" % (nm, side))
        eb.head = P(a); eb.tail = P(b); eb.use_deform = True
        if prev:
            eb.parent = prev; eb.use_connect = True
        prev = eb
        bones.append(eb.name)

    segs = [(P(shoulder), P(elbow)), (P(elbow), P(wrist)), (P(wrist), P(dmax))]
    dists = sorted(min(seg_dist(p, h, t) for h, t in segs) for p in ps)
    k = len(dists)
    report["sides"][side] = dict(
        verts=len(vs), shoulder_d=round(shoulder, 4), elbow_d=round(elbow, 4),
        wrist_d=round(wrist, 4), tip_d=round(dmax, 4),
        uarm_mm=round((elbow - shoulder) * H * 1000, 1),
        fore_mm=round((wrist - elbow) * H * 1000, 1),
        hand_mm=round((dmax - wrist) * H * 1000, 1),
        reach_p50=round(dists[k // 2] * 1000, 1),
        reach_p90=round(dists[k // 10] * 1000, 1),
        reach_max=round(dists[-1] * 1000, 1),
        axis_fit=dict(a=round(afit, 4), b=round(bfit, 4)))
bpy.ops.object.mode_set(mode="OBJECT")
print("CMP " + json.dumps(report, ensure_ascii=False))

# 静默失败探针：连通块把袖焊在躯干上时，shoulder_d 会跳到臂展以内却没任何报错。
# 这类结果"看起来及格"，必须主动喊出来，否则会忘了 UV 这条路（§二十.156）。
_probe = []
for _s, _d in (report.get("sides") or {}).items():
    if isinstance(_d, dict) and _d.get("shoulder_d", 0) > 0.30 and _d.get("tip_d", 0) > 0.38:
        _probe.append("%s shoulder_d=%.3f tip_d=%.3f" % (_s, _d["shoulder_d"], _d["tip_d"]))
if _probe:
    print("CMP PROBE ARM_WELDED_TO_BODY " + " | ".join(_probe))
    print("CMP PROBE  袖与躯干在同一连通块 -> island_pick.py 看 UV 岛，再 rig_from_uvisland.py --sleeve/--hand")
    report["probe"] = "ARM_WELDED_TO_BODY"


if save:
    bpy.ops.wm.save_as_mainfile(filepath=save)

if rdir:
    os.makedirs(rdir, exist_ok=True)
    arm_roots = {rec["root"] for rec, _ in arm_comps}
    if not me.color_attributes:
        me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    col = me.color_attributes["Col"]
    rootof = {}
    for r, vs in comps.items():
        for i in vs:
            rootof[i] = r
    for i in range(len(me.vertices)):
        if rootof[i] in arm_roots:
            col.data[i].color = (0.25, 0.85, 0.35, 1)
        else:
            col.data[i].color = (0.72, 0.72, 0.75, 1)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "FLAT"
    sc.display.shading.color_type = "VERTEX"
    sc.render.resolution_x = 900; sc.render.resolution_y = 620
    cd = bpy.data.cameras.new("c"); cd.type = "ORTHO"; cd.ortho_scale = spans[lat] * 1.25
    cam = bpy.data.objects.new("c", cd); sc.collection.objects.link(cam); sc.camera = cam
    c = Vector(((max(p.x for p in pts) + min(p.x for p in pts)) / 2,
                (max(p.y for p in pts) + min(p.y for p in pts)) / 2,
                (max(p.z for p in pts) + min(p.z for p in pts)) / 2))
    dv = Vector((0, 0, 1))
    cam.location = c + dv * spans[lat] * 2
    cam.rotation_mode = "QUATERNION"; cam.rotation_quaternion = dv.to_track_quat("Z", "Y")
    tag = os.path.splitext(os.path.basename(src))[0]
    sc.render.filepath = os.path.join(rdir, "split_%s_top.png" % tag)
    bpy.ops.render.render(write_still=True)
    print("CMP render " + sc.render.filepath)
