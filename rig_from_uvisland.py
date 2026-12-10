"""按 UV 岛分件 → 建手臂链 → 量 reach（§二十.155）。

为什么必须用 UV 岛而不是连通块：
  这类 Tripo 件没有裸皮肤手臂，**袖子本身就是手臂表面**，且袖子与躯干在肩部焊成同一块拓扑。
  连通块只能分出掌；UV 岛能把袖从躯干上分开（实测袖岛 d 0.073→0.295，躯干岛 d 0→0.09）。

岛识别（几何判据，不用岛序号）：
  袖件 = dmin<0.13 且 0.22<dmax<0.36 且 竖直厚度<0.12 且 高度带落在 0.68–0.88
  手件 = dmin>0.28 且 dmax>0.40 且 竖直厚度<0.06
骨：肩=袖件 dmin，腕=手件 dmin，指尖=最大 d；肘为注入（17.5:15.2），标注在产物里。

用法: blender -b --factory-startup -P rig_from_uvisland.py -- <in.glb> [--render <dir>] [--save <out.blend>]
"""
import bpy, sys, os, json
from mathutils import Vector
from collections import defaultdict

A = sys.argv[sys.argv.index("--") + 1:]
src = A[0]
rdir = A[A.index("--render") + 1] if "--render" in A else None
save = A[A.index("--save") + 1] if "--save" in A else None

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
o = [x for x in bpy.data.objects if x.type == "MESH"][0]
me = o.data
M = o.matrix_world
uv = me.uv_layers[0].data

key = {}
def kof(vi, u, v):
    k = (vi, round(u, 4), round(v, 4))
    if k not in key:
        key[k] = len(key)
    return key[k]

parent = []
def find(a):
    while parent[a] != a:
        parent[a] = parent[parent[a]]; a = parent[a]
    return a
def union(a, b):
    ra, rb = find(a), find(b)
    if ra != rb:
        parent[rb] = ra

for poly in me.polygons:
    ks = []
    for li in poly.loop_indices:
        ks.append(kof(me.loops[li].vertex_index, uv[li].uv[0], uv[li].uv[1]))
    if len(parent) < len(key):
        parent.extend(range(len(parent), len(key)))
    for i in range(1, len(ks)):
        union(ks[0], ks[i])
if len(parent) < len(key):
    parent.extend(range(len(parent), len(key)))

isl = defaultdict(set)
for k, i in key.items():
    isl[find(i)].add(k[0])

pts = [M @ v.co for v in me.vertices]
spans = [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]
up = max(range(3), key=lambda i: spans[i])
rest = [i for i in range(3) if i != up]
lat = max(rest, key=lambda i: spans[i])
H = spans[up]
lo = min(p[up] for p in pts)
clat = (max(p[lat] for p in pts) + min(p[lat] for p in pts)) / 2

info = []
for root, vs in isl.items():
    ps = [pts[i] for i in vs]
    dmin = min(abs((q[lat] - clat) / H) for q in ps)
    dmax = max(abs((q[lat] - clat) / H) for q in ps)
    vmin = min((q[up] - lo) / H for q in ps); vmax = max((q[up] - lo) / H for q in ps)
    side = "L" if (sum((q[lat] - clat) for q in ps) / len(ps)) > 0 else "R"
    info.append(dict(root=root, n=len(vs), dmin=round(dmin, 4), dmax=round(dmax, 4),
                     vmin=round(vmin, 4), vmax=round(vmax, 4),
                     vthick=round(vmax - vmin, 4), side=side))

sleeve = [r for r in info if r["dmin"] < 0.13 and 0.22 < r["dmax"] < 0.36
          and r["vthick"] < 0.12 and 0.68 <= (r["vmin"] + r["vmax"]) / 2 <= 0.88]
hand = [r for r in info if r["dmin"] > 0.28 and r["dmax"] > 0.40 and r["vthick"] < 0.06]
print("UVI islands=%d sleeve=%d hand=%d" % (len(info), len(sleeve), len(hand)))
for r in sleeve:
    print("UVI  SLEEVE %s n=%d d=[%.3f,%.3f] v=[%.3f,%.3f]" % (r["side"], r["n"], r["dmin"], r["dmax"], r["vmin"], r["vmax"]))
for r in hand:
    print("UVI  HAND   %s n=%d d=[%.3f,%.3f] v=[%.3f,%.3f]" % (r["side"], r["n"], r["dmin"], r["dmax"], r["vmin"], r["vmax"]))

rig_arm = bpy.data.armatures.new("DEF_Rig")
rig = bpy.data.objects.new("DEF_Rig", rig_arm)
bpy.context.scene.collection.objects.link(rig)
bpy.context.view_layer.objects.active = rig
bpy.ops.object.mode_set(mode="EDIT")

rep = dict(source=os.path.basename(src), H=round(H, 4), verts=len(pts),
           islands=len(info), sides={})
for side in ("L", "R"):
    sl = [r for r in sleeve if r["side"] == side]
    hd = [r for r in hand if r["side"] == side]
    if not sl or not hd:
        rep["sides"][side] = dict(status="MISSING_SLEEVE_OR_HAND")
        continue
    shoulder = min(r["dmin"] for r in sl)
    sleeve_end = max(r["dmax"] for r in sl)
    # 腕取"袖口末端"而不是"手套起点"：两者之间 14mm 是袖口缝，落进去会判离体
    wrist = sleeve_end
    # 指尖内收 1% 臂展，避免端点正好压在网格面上
    tip = max(r["dmax"] for r in hd) - 0.01
    vsw = sorted(((pts[i][up] - lo) / H for r in sl for i in isl[r["root"]]))
    vc = vsw[len(vsw) // 2]
    # 臂轴回归（袖件顶点）
    sx = sy = sxx = sxy = 0.0; n = 0
    sgn = 1.0 if side == "L" else -1.0
    for r in sl:
        for i in isl[r["root"]]:
            p = pts[i]
            ad = (p[lat] - clat) / H * sgn
            vv = (p[up] - lo) / H
            sx += ad; sy += vv; sxx += ad * ad; sxy += ad * vv; n += 1
    bfit = 0.0; afit = vc
    if n > 20 and abs(n * sxx - sx * sx) > 1e-12:
        bfit = (n * sxy - sx * sy) / (n * sxx - sx * sx)
        afit = (sy - bfit * sx) / n
    elbow = shoulder + (wrist - shoulder) * (17.5 / (17.5 + 15.2))

    # 中线：按 d 分箱取 (up, dep) 质心，再线性插值 —— 直线穿越会把肘/腕顶到网格外
    cb = defaultdict(lambda: [0, 0.0, 0.0, 0.0])
    dep = [i for i in range(3) if i not in (up, lat)][0]
    for r in sl + hd:
        for i in isl[r["root"]]:
            q = pts[i]
            ad = (q[lat] - clat) / H * sgn
            b = round(ad / 0.01)
            e = cb[b]; e[0] += 1; e[1] += (q[up] - lo) / H; e[2] += q[dep]
    ctr = {}
    for b, e in cb.items():
        if e[0] >= 3:
            ctr[b * 0.01] = (e[1] / e[0], e[2] / e[0])
    ks = sorted(ctr)

    def P(d):
        p = Vector((0, 0, 0))
        p[lat] = clat + sgn * d * H
        if not ks:
            p[up] = lo + (afit + bfit * d) * H
            p[dep] = (max(q[dep] for q in pts) + min(q[dep] for q in pts)) / 2
            return p
        if d <= ks[0]:
            u, dp = ctr[ks[0]]
        elif d >= ks[-1]:
            u, dp = ctr[ks[-1]]
        else:
            j = max(j for j in range(len(ks)) if ks[j] <= d)
            j2 = min(j + 1, len(ks) - 1)
            t = (d - ks[j]) / max(1e-9, (ks[j2] - ks[j]))
            u = ctr[ks[j]][0] * (1 - t) + ctr[ks[j2]][0] * t
            dp = ctr[ks[j]][1] * (1 - t) + ctr[ks[j2]][1] * t
        p[up] = lo + u * H
        p[dep] = dp
        return p

    prev = None
    for nm, a, b in (("upper_arm", shoulder, elbow), ("forearm", elbow, wrist), ("hand", wrist, tip)):
        eb = rig_arm.edit_bones.new("DEF-%s.%s" % (nm, side))
        eb.head = P(a); eb.tail = P(b); eb.use_deform = True
        if prev:
            eb.parent = prev; eb.use_connect = True
        prev = eb
    segs = [(P(shoulder), P(elbow)), (P(elbow), P(wrist)), (P(wrist), P(tip))]
    def sd(p, h, t):
        ht = t - h; L2 = ht.length_squared
        if L2 < 1e-12:
            return (p - h).length
        u = max(0.0, min(1.0, (p - h).dot(ht) / L2))
        return (p - (h + ht * u)).length
    dsl = sorted(min(sd(pts[i], h, t) for h, t in segs) for r in sl for i in isl[r["root"]])
    dhd = sorted(min(sd(pts[i], h, t) for h, t in segs) for r in hd for i in isl[r["root"]])
    def pct(a, q):
        return a[min(len(a) - 1, int(q * (len(a) - 1)))] * 1000
    dsel = sorted(dsl + dhd)
    k = len(dsel)
    rep["sides"][side] = dict(
        sleeve_verts=sum(r["n"] for r in sl), hand_verts=sum(r["n"] for r in hd),
        shoulder_d=round(shoulder, 4), wrist_d=round(wrist, 4), tip_d=round(tip, 4),
        uarm_fore_mm=round((wrist - shoulder) * H * 1000, 1),
        hand_mm=round((tip - wrist) * H * 1000, 1),
        reach_p50=round(pct(dsel, 0.50), 1),
        reach_p90=round(pct(dsel, 0.90), 1),
        reach_max=round(dsel[-1] * 1000, 1),
        sleeve_p90=round(pct(dsl, 0.90), 1),
        hand_p90=round(pct(dhd, 0.90), 1),
        elbow_source="inject:17.5:15.2", centerline_bins=len(ks),
        axis_fit=dict(a=round(afit, 4), b=round(bfit, 4), n=n))
bpy.ops.object.mode_set(mode="OBJECT")
print("UVI " + json.dumps(rep, ensure_ascii=False))

if save:
    bpy.ops.wm.save_as_mainfile(filepath=save)
if rdir:
    os.makedirs(rdir, exist_ok=True)
    if not me.color_attributes:
        me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    col = me.color_attributes["Col"]
    sl_roots = {r["root"] for r in sleeve}
    hd_roots = {r["root"] for r in hand}
    owner = {}
    for r in info:
        for i in isl[r["root"]]:
            owner[i] = r["root"]
    for i in range(len(me.vertices)):
        rt = owner.get(i)
        if rt in sl_roots:
            col.data[i].color = (0.25, 0.85, 0.35, 1)
        elif rt in hd_roots:
            col.data[i].color = (0.95, 0.85, 0.2, 1)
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
    sc.render.filepath = os.path.join(rdir, "uvsplit_%s_top.png" % tag)
    bpy.ops.render.render(write_still=True)
    print("UVI render " + sc.render.filepath)
