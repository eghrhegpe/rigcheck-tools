"""EXPERIMENT（手臂分件实验分支，arm_lab 专用）—— 非通用建骨入口；通用入口见 run.py skelbuild / tools/rig/STANDARD.md。
从连通壳建手臂链（M0 路线，§二十.161）。

用于"手臂是独立壳"的件（莲系）。与 UV 岛版的差异：
  袖岛版靠纹理缝，本版靠物理壳；肩段若仍属躯干壳，肩点只能按比例注入。

工序：
  1. 合并 glb 全部 mesh node（不合并会静默只量第一个，§二十.160 教训）
  2. 位置焊接 → core.topo.components
  3. 每侧选"外侧臂壳"：dmax>0.30 且 dmin<0.25 且竖直厚度<0.15，取点数最多者
  4. 骨比例投影：肩=--shoulder-d（默认 0.075H），肘/腕按医学 17.5:15.2:10.8 在
     [shoulder, tip] 上分配；若肘或腕落在臂壳 d 范围外则报 ELBOW_OUTSIDE_SHELL
  5. 中线：对 d 分箱取 (up, dep) 质心，限制 v∈[0.68,0.84] 与同侧，再插值

用法:
  blender -b --factory-startup -P rig_from_shell.py -- <in.glb> [--shoulder-d 0.075] \
          [--render dir] [--save out.blend]
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import read_json  # noqa: E402
import bpy, sys, os, json
import numpy as np
from collections import defaultdict
from mathutils import Vector

A = sys.argv[sys.argv.index("--") + 1:]
src = A[0]
rdir = A[A.index("--render") + 1] if "--render" in A else None
save = A[A.index("--save") + 1] if "--save" in A else None
sh_d = float(A[A.index("--shoulder-d") + 1]) if "--shoulder-d" in A else 0.075
sh_d_given = "--shoulder-d" in A   # 显式给了就必须生效，不能再被 joints 覆盖
JNT = read_json(A[A.index("--joints") + 1]) if "--joints" in A else None

from core.topo import components  # noqa

U, F, HD = 17.5, 15.2, 10.8   # 上臂/前臂/手 占身高%

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
ms = [x for x in bpy.data.objects if x.type == "MESH" and len(x.data.vertices)]
n_obj = len(ms)
# 部件身份必须在 join **前**落到顶点属性上：Tripo 的 glb 自带 103 个 tripo_part_N 对象，
# join 之后对象名消失，只剩这一列整型能告诉我们"这块布是哪个部件"
if n_obj > 1:
    for x in ms:
        name = x.name.split("_")[-1]
        pid = int(name) if name.isdigit() else -1
        att = x.data.attributes.get("part")
        if att is None:
            att = x.data.attributes.new("part", "INT", "POINT")
        att.data.foreach_set("value", np.full(len(x.data.vertices), pid, dtype=np.int32))
if n_obj > 1:
    bpy.ops.object.select_all(action="DESELECT")
    for x in ms:
        x.select_set(True)
    bpy.context.view_layer.objects.active = ms[0]
    bpy.ops.object.join()
o = ms[0]
me = o.data
M = o.matrix_world
pts = [M @ v.co for v in me.vertices]
n = len(pts)
P = np.array([[p.x, p.y, p.z] for p in pts])

spans = P.max(0) - P.min(0)
up = int(np.argmax(spans))
rest = [i for i in range(3) if i != up]
lat = rest[int(np.argmax([spans[i] for i in rest]))]
dep = [i for i in range(3) if i not in (up, lat)][0]
H = float(spans[up]); lo = float(P[:, up].min())
clat = (float(P[:, lat].max()) + float(P[:, lat].min())) / 2
d = np.abs(P[:, lat] - clat) / H
v = (P[:, up] - lo) / H
side_of = np.where(P[:, lat] - clat > 0, 1, -1)   # +1 = L

E = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges], dtype=np.int64)
Q = np.round(P / 1e-5).astype(np.int64)
_u, _i, inv = np.unique(Q, axis=0, return_index=True, return_inverse=True)
inv = inv.reshape(-1)
n_u = int(inv.max() + 1)
lab_u, sz = components(n_u, inv[E])
lab = lab_u[inv]

if JNT:
    # 参照件的自动绑定左右不对称（莲 L/R 肘差 8mm、腕差 12mm）；骨架必须镜像
    _ds = [(v["d_shoulder"], v["d_elbow"], v["d_wrist"]) for k, v in JNT.items()
           if isinstance(v, dict) and "d_elbow" in v]
    if _ds:
        _m = [sum(x) / len(_ds) for x in zip(*_ds)]
        JNT = {"_sym": True, "L": dict(d_shoulder=_m[0], d_elbow=_m[1], d_wrist=_m[2]),
               "R": dict(d_shoulder=_m[0], d_elbow=_m[1], d_wrist=_m[2])}
        print("SHELL symmetrize joints: shoulder=%.4f elbow=%.4f wrist=%.4f (n=%d)" % (
            _m[0], _m[1], _m[2], len(_ds)))

print("SHELL objs=%d verts=%d uniq=%d shells=%d" % (n_obj, n, n_u, len(sz)))

rep = dict(source=os.path.basename(src), objs=n_obj, verts=n, uniq=n_u,
           shells=int(len(sz)), shoulder_d=sh_d, sides={})
arm = {}
for sgn, name in ((1, "L"), (-1, "R")):
    best = None
    for c, s in enumerate(sz):
        m = lab == c
        if m.sum() < 100:
            continue
        if np.mean(side_of[m]) * sgn < 0.6:      # 该壳主要在这一侧
            continue
        dd = d[m]; vv = v[m]
        if dd.max() > 0.30 and dd.min() < 0.25 and (vv.max() - vv.min()) < 0.15:
            if best is None or m.sum() > best[1].sum():
                best = (c, m)
    if best is None:
        rep["sides"][name] = dict(status="NO_ARM_SHELL")
        print("SHELL %s NO_ARM_SHELL" % name)
        continue
    c, m = best
    arm[name] = (c, m)
    print("SHELL %s arm_shell=C%02d n=%d d=[%.3f,%.3f] v=[%.3f,%.3f]" % (
        name, c + 1, m.sum(), d[m].min(), d[m].max(), v[m].min(), v[m].max()))

# 中线：d 分箱质心（限制高度带与同侧）
bins = defaultdict(lambda: [0, 0.0, 0.0])
BIN = 0.01
for sgn, name in ((1, "L"), (-1, "R")):
    if name not in arm:
        continue
    sel = (np.abs(side_of - sgn) < 1) & (v > 0.68) & (v < 0.84) & (d > sh_d * 0.95) & (d < 0.42)
    for i in np.nonzero(sel)[0]:
        b = round(d[i] / BIN)
        e = bins[(name, b)]
        e[0] += 1; e[1] += v[i]; e[2] += P[i, dep]
ctr = {}
for (name, b), e in bins.items():
    if e[0] >= 3:
        ctr[(name, round(b * BIN, 3))] = (e[1] / e[0], e[2] / e[0])
print("SHELL centerline_bins L=%d R=%d" % (
    sum(1 for k in ctr if k[0] == "L"), sum(1 for k in ctr if k[0] == "R")))

rig_arm = bpy.data.armatures.new("DEF_Rig")
rig = bpy.data.objects.new("DEF_Rig", rig_arm)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")

for sgn, name in ((1, "L"), (-1, "R")):
    if name not in arm:
        continue
    c, m = arm[name]
    tip = float(d[m].max()) - 0.01
    if JNT and name in JNT and "d_elbow" in JNT[name]:
        # 同源带骨骼件的实测关节（§二十.162）：上臂只占总臂 43%，医学口径 53.5% 会把肘推外 20+mm
        sh_d_n = JNT[name]["d_shoulder"]
        elbow = JNT[name]["d_elbow"]
        wrist = JNT[name]["d_wrist"]
        src = "joints:%s" % os.path.basename(A[A.index("--joints") + 1])
    else:
        span_ = tip - sh_d
        tot = U + F + HD
        sh_d_n = sh_d
        elbow = sh_d + span_ * U / tot
        wrist = sh_d + span_ * (U + F) / tot
        src = "proportion:17.5:15.2:10.8"
    # 显式 --shoulder-d 优先；否则才用实测关节
    sh_use = sh_d if sh_d_given else sh_d_n
    if sh_d_given and abs(sh_d - sh_d_n) > 1e-6:
        print("SHELL shoulder override: joints=%.4f -> cli=%.4f" % (sh_d_n, sh_d))
    span = tip - sh_use
    ks = sorted([k[1] for k in ctr if k[0] == name])
    if not ks:
        rep["sides"][name] = dict(status="NO_CENTERLINE")
        continue

    def P3(dd):
        p = Vector((0, 0, 0))
        p[lat] = clat + sgn * dd * H
        if dd <= ks[0]:
            uu, dp = ctr[(name, ks[0])]
        elif dd >= ks[-1]:
            uu, dp = ctr[(name, ks[-1])]
        else:
            j = max(j for j in range(len(ks)) if ks[j] <= dd)
            j2 = min(j + 1, len(ks) - 1)
            t = (dd - ks[j]) / max(1e-9, ks[j2] - ks[j])
            uu = ctr[(name, ks[j])][0] * (1 - t) + ctr[(name, ks[j2])][0] * t
            dp = ctr[(name, ks[j])][1] * (1 - t) + ctr[(name, ks[j2])][1] * t
        p[up] = lo + uu * H
        p[dep] = dp
        return p

    prev = None
    for nm, a, b in (("upper_arm", sh_use, elbow), ("forearm", elbow, wrist), ("hand", wrist, tip)):
        eb = rig_arm.edit_bones.new("DEF-%s.%s" % (nm, name))
        eb.head = P3(a); eb.tail = P3(b); eb.use_deform = True
        if prev:
            eb.parent = prev; eb.use_connect = True
        prev = eb
    cover = (wrist <= float(d[m].max())) and (elbow >= float(d[m].min()) - 0.02)
    rep["sides"][name] = dict(
        arm_shell="C%02d" % (c + 1), shell_n=int(m.sum()),
        shell_d=[round(float(d[m].min()), 4), round(float(d[m].max()), 4)],
        shoulder_d=round(sh_use, 4), elbow_d=round(elbow, 4), wrist_d=round(wrist, 4),
        tip_d=round(tip, 4),
        uarm_mm=round((elbow - sh_use) * H * 1000, 1),
        fore_mm=round((wrist - elbow) * H * 1000, 1),
        hand_mm=round((tip - wrist) * H * 1000, 1),
        arm_total_mm=round(span * H * 1000, 1),
        ratio_medical=round(span * H / 0.435, 3),
        shell_covers_elbow_wrist=bool(cover),
        elbow_source=src)
    if not cover:
        print("SHELL WARN %s ELBOW_OR_WRIST_OUTSIDE_SHELL elbow=%.3f wrist=%.3f shell=[%.3f,%.3f]" % (
            name, elbow, wrist, d[m].min(), d[m].max()))
bpy.ops.object.mode_set(mode="OBJECT")
print("SHELL " + json.dumps(rep, ensure_ascii=False))

if save:
    bpy.ops.wm.save_as_mainfile(filepath=save)
if rdir:
    os.makedirs(rdir, exist_ok=True)
    if not me.color_attributes:
        me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    col = me.color_attributes["Col"]
    for i in range(n):
        base = (0.72, 0.72, 0.75, 1)
        if "L" in arm and lab[i] == arm["L"][0]:
            base = (0.25, 0.85, 0.35, 1)
        elif "R" in arm and lab[i] == arm["R"][0]:
            base = (0.95, 0.72, 0.15, 1)
        col.data[i].color = base
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "FLAT"
    sc.display.shading.color_type = "VERTEX"
    sc.render.resolution_x = 900; sc.render.resolution_y = 620
    cd = bpy.data.cameras.new("c"); cd.type = "ORTHO"; cd.ortho_scale = float(spans[lat]) * 1.25
    cam = bpy.data.objects.new("c", cd); sc.collection.objects.link(cam); sc.camera = cam
    cx = (float(P[:, 0].max()) + float(P[:, 0].min())) / 2
    cy = (float(P[:, 1].max()) + float(P[:, 1].min())) / 2
    cz = (float(P[:, 2].max()) + float(P[:, 2].min())) / 2
    # 相机必须沿"前后轴(dep)"看，否则竖轴是 z 的件会被拍成头顶
    axis = Vector((0, 0, 0)); axis[dep] = 1.0
    cam.location = Vector((cx, cy, cz)) + axis * float(spans[lat]) * 2
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = axis.to_track_quat("Z", "Y")
    tag = os.path.splitext(os.path.basename(src))[0]
    sc.render.filepath = os.path.join(rdir, "shellarm_%s_top.png" % tag)
    bpy.ops.render.render(write_still=True)
    print("SHELL render " + sc.render.filepath)
