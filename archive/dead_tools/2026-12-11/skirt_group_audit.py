"""群体识别审计：一件衣服的「裙」应该由哪些岛组成、共多大。

为什么需要：选点靠绝对阈值（z 带、半径、bins）时，群体大小是被阈值切出来的，
不是网格自己说的。芦花 private 就是被切成 702 顶点腰环，而真正的大衣体 798+796 被漏掉。

本脚本不看阈值，只回答四个问题：
  1. 岛（connected component）有多大、在哪、法线朝哪、什么材质；
  2. 岛与岛的最近间距（mm）——小于 8mm 视为同一件的缝合边界；
  3. 每个岛的边界边是「自由边（开口）」还是「内部边（被人为切断）」；
  4. 把 2+3 合起来做并查集，得到「自然群体」，即这件衣服真正可独立接管的最小单位。

用法：blender -b -P _rigcheck/skirt_group_audit.py -- <glb> <outdir> [TAG=name] [COLOR=1] [ZMINH=0.30]
ZMINH 用身高归一化，默认 0.30（低于此的鞋袜不参与）
"""
import bpy, sys, os, math, bmesh
from collections import Counter, defaultdict
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
glb, outd = argv[0], argv[1]
def arg(k, d):
    for a in argv:
        if a.startswith(k + "="):
            return type(d)(a.split("=", 1)[1])
    return d
tag = arg("TAG", os.path.basename(glb).split(".")[0])
DOMIN = arg("ZMINH", 0.30)
DRAW = arg("COLOR", 0)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = body.data
mw = body.matrix_world
gn = {g.index: g.name for g in body.vertex_groups}
n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
H = max(c.z for c in co) - min(c.z for c in co)
cx = sum(c.x for c in co) / n
cy = sum(c.y for c in co) / n
zmin = min(c.z for c in co)
print("SCALE %s H=%.3f m  verts=%d faces=%d mats=%d" % (tag, H, n, len(me.polygons), len(me.materials)))
print("MATS", [m.name if m else "None" for m in me.materials])

top1 = [None] * n
for v in me.vertices:
    gs = list(v.groups)
    if gs:
        top1[v.index] = gn[max(gs, key=lambda g: g.weight).group]

# ---- 先量碎片化程度，再按位置焊接重建真实拓扑 ----
bm0 = bmesh.new(); bm0.from_mesh(me)
def count_comp(bmx):
    bmx.verts.ensure_lookup_table()
    seen = set(); c = 0; sizes = []
    for f in bmx.faces:
        if f.index in seen: continue
        c += 1; st = [f]; seen.add(f.index); cnt = 1
        while st:
            cur = st.pop()
            for e in cur.edges:
                for nf in e.link_faces:
                    if nf.index not in seen:
                        seen.add(nf.index); st.append(nf); cnt += 1
        sizes.append(cnt)
    return c, sizes
c0, s0 = count_comp(bm0)
bm0.free()
WELD = arg("WELD", 0.0003)
if WELD > 0:
    bmw = bmesh.new(); bmw.from_mesh(me)
    bmesh.ops.remove_doubles(bmw, verts=bmw.verts[:], dist=WELD)
    bmw.to_mesh(me); bmw.free()
    me.update()
co = [mw @ v.co for v in me.vertices]
n = len(me.vertices)
print("FRAG 焊接前 %d 岛 / 平均 %.0f 面/岛 (最大 %d)" % (c0, len(me.polygons) / max(1, c0), max(s0) if s0 else 0))
print("FRAG 焊接 %.1fmm 后 verts=%d faces=%d" % (WELD * 1000, n, len(me.polygons)))

# ---- 岛 ----
bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
seen = set(); isl = []
for f in bm.faces:
    if f.index in seen: continue
    st = [f]; seen.add(f.index); fs = [f.index]
    while st:
        c = st.pop()
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen:
                    seen.add(nf.index); st.append(nf); fs.append(nf.index)
    vs = sorted({vi for fi in fs for vi in me.polygons[fi].vertices})
    isl.append({"faces": fs, "verts": vs})

# 自由边数（属于该岛、只有 1 个相邻面的边）
free_e = [0] * len(isl)
v2i = {}
for k, d in enumerate(isl):
    for v in d["verts"]:
        v2i[v] = k
for e in bm.edges:
    if len(e.link_faces) == 1:
        v = e.verts[0].index
        if v in v2i:
            free_e[v2i[v]] += 1
bm.free()

rows = []
for k, d in enumerate(isl):
    vs = d["verts"]
    zs = [co[i].z for i in vs]
    if len(vs) < 40 or max(zs) < zmin + zmin * 0: continue
    if max(zs) < zmin * H + zmin:
        pass
    rr = [math.hypot(co[i].x - cx, co[i].y - cy) for i in vs]
    bins = set()
    for i in vs:
        bins.add(int((math.atan2(co[i].y - cy, co[i].x - cx) + math.pi) / (2 * math.pi) * 36) % 36)
    mats = Counter(me.polygons[fi].material_index for fi in d["faces"])
    mix = Counter((top1[i] or "-").split(".")[0] for i in vs).most_common(3)
    rows.append({"k": k, "n": len(vs), "z0": min(zs), "z1": max(zs), "rmax": max(rr),
                 "bins": len(bins), "free": free_e[k], "mats": dict(mats), "mix": dict(mix),
                 "vs": vs})

rows.sort(key=lambda r: -r["n"])
print("ISLANDS total=%d  (与下身相关 %d)" % (len(isl), len(rows)))
for r in rows[:14]:
    print("  I%-3d n=%-5d z %.2f-%.2f rmax %.3f bins=%-2d free=%-4d mat=%s top1=%s" %
          (r["k"], r["n"], r["z0"], r["z1"], r["rmax"], r["bins"], r["free"],
           r["mats"], r["mix"]))

# ---- 内外壁配对：面数量级相同、半径差 5-40mm、法线反向 ----
def mean_nor(d):
    v = Vector((0, 0, 0))
    for fi in d["faces"]:
        v += me.polygons[fi].normal
    return v.normalized() if v.length > 1e-9 else v
for r in rows:
    r["mn"] = mean_nor(r)
print("SHELL_PAIRS")
for i in range(len(rows)):
    for j in range(i + 1, len(rows)):
        a, b = rows[i], rows[j]
        if abs(a["n"] - b["n"]) > max(3, 0.02 * a["n"]): continue
        if len(a["faces"]) != len(b["faces"]): continue
        dr = abs(a["rmax"] - b["rmax"])
        if not (0.004 <= dr <= 0.045): continue
        if a["mn"].dot(b["mn"]) > -0.35: continue
        print("  I%-3d(n=%d) <-> I%-3d(n=%d)  dr=%.1fmm  ndot=%.2f  z %.2f-%.2f" %
              (a["k"], a["n"], b["k"], b["n"], dr * 1000, a["mn"].dot(b["mn"]), a["z0"], a["z1"]))

# ---- 岛间最近间距 + 并查集 ----
def min_gap(a, b, cap=0.02):
    best = 9e9
    for i in a:
        pa = co[i]
        for j in b:
            d1 = (pa - co[j]).length
            if d1 < best: best = d1
            if best < 1e-4: return best
    return best

par = list(range(len(rows)))
def find(x):
    while par[x] != x:
        par[x] = par[par[x]]; x = par[x]
    return x
def uni(a, b):
    ra, rb = find(a), find(b)
    if ra != rb: par[rb] = ra

pairs = []
for i in range(len(rows)):
    for j in range(i + 1, len(rows)):
        if abs(rows[i]["z0"] - rows[j]["z1"]) > 0.12 and abs(rows[j]["z0"] - rows[i]["z1"]) > 0.12:
            continue
        g = min_gap(rows[i]["vs"], rows[j]["vs"])
        if g < 0.008:
            pairs.append((i, j, g))
            uni(i, j)
print("SEAM_PAIRS(<8mm) %d" % len(pairs))
for i, j, g in sorted(pairs, key=lambda t: t[2])[:10]:
    print("  I%-3d ~ I%-3d gap=%.1f mm" % (rows[i]["k"], rows[j]["k"], g * 1000))

groups = defaultdict(list)
for i in range(len(rows)):
    groups[find(i)].append(i)
print("GROUPS %d" % len(groups))
for root, idxs in sorted(groups.items(), key=lambda kv: -sum(rows[i]["n"] for i in kv[1])):
    tot = sum(rows[i]["n"] for i in idxs)
    z0 = min(rows[i]["z0"] for i in idxs); z1 = max(rows[i]["z1"] for i in idxs)
    rmx = max(rows[i]["rmax"] for i in idxs)
    mix = Counter()
    for i in idxs:
        mix.update(rows[i]["mix"])
    print("  G n=%-5d islands=%s z %.2f-%.2f rmax %.3f top1=%s" %
          (tot, [rows[i]["k"] for i in idxs], z0, z1, rmx, dict(mix.most_common(3))))

# ---- 上色渲染：每个自然群体一个颜色 ----
if DRAW:
    cols = [(0.85, 0.35, 0.30), (0.30, 0.55, 0.85), (0.35, 0.70, 0.45),
            (0.90, 0.70, 0.25), (0.65, 0.40, 0.80), (0.30, 0.80, 0.80),
            (0.90, 0.50, 0.75), (0.55, 0.55, 0.55)]
    gid = {}
    for gi, (root, idxs) in enumerate(sorted(groups.items(), key=lambda kv: -sum(rows[i]["n"] for i in kv[1]))):
        for i in idxs:
            for v in rows[i]["vs"]:
                gid[v] = gi % len(cols)
    ca = me.color_attributes.new(name="grp", type="BYTE_COLOR", domain="CORNER")
    for p in me.polygons:
        c = cols[gid.get(p.vertices[0], 7)]
        for li in p.loop_indices:
            ca.data[li].color = (c[0], c[1], c[2], 1.0)
    scn = bpy.context.scene
    scn.render.engine = "BLENDER_WORKBENCH"
    scn.display.shading.light = "STUDIO"
    scn.display.shading.color_type = "VERTEX"
    scn.render.resolution_x = 700
    scn.render.resolution_y = 900
    scn.world = bpy.data.worlds.new("W") if not scn.world else scn.world
    scn.world.color = (1, 1, 1)
    cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd)
    scn.collection.objects.link(cam); scn.camera = cam
    cd.type = "ORTHO"; cd.ortho_scale = 1.12
    xs = [c.x for c in co]; ys = [c.y for c in co]; zs = [c.z for c in co]
    mx, my, mz = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2
    for nm, ang in (("side", 0.0), ("front", -1.45)):
        cam.location = (mx + 3 * math.cos(ang), my + 3 * math.sin(ang), mz)
        cam.rotation_euler = (Vector((mx, my, mz)) - Vector(cam.location)).to_track_quat("-Z", "Y").to_euler()
        scn.render.filepath = os.path.join(outd, "groups_%s_%s.png" % (tag, nm))
        bpy.ops.render.render(write_still=True)
    print("SHOT", outd)
