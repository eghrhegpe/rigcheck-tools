"""给新生成源做「最小承载骨 + 裙层权重」：只建 pelvis/thigh 四根骨，只给裙岛和腿岛权重。

定位全部从网格自己量（不继承旧骨架）：
- 腿岛 = z 在 0.10–0.52、bins≤14、rmax<0.16 的两个大岛，按 x 中心分左右；
- 髋点 = 腿岛最高点；膝/踝 = 腿岛最低点；
- 骨盆中心 = 两髋中点。

裙权重：环向 36 bins 判群体 → 角向 10cm 过渡带线性混合绑 thigh.L/R，靠近腰口的部分渐变为 pelvis。

用法：blender -b -P _rigcheck/skirt_rig_min.py -- <mesh.glb> <out.glb> [ZCAP=0.68] [BAND=0.10]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import rigcheck_util as ru
from core.rig import new_bone
import bpy, sys, math, bmesh
from collections import Counter
from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
src, outg = argv[0], argv[1]
def arg(k, d):
    return ru.cliop(argv, k, d, eq=True)
ZCAP = arg("ZCAP", 0.68); BAND = arg("BAND", 0.10); FILLBODY = arg("FILLBODY", 1)
WPZ = arg("WPZ", 0.10)
SKB = arg("SKB", 1)
HIPZ = arg("HIPZ", 0.0)   # 0=自测（腿筒最高点）；给值则强制髋高，用于跨版本可比的夹具      # 1=裙层绑独立裙骨（挂 pelvis 下），0=直接绑 thigh   # 腰口渐变带高度：越大越「腰固定、下摆随腿」

bpy.ops.wm.read_factory_settings(use_empty=True)
if src.lower().endswith(".obj"): bpy.ops.wm.obj_import(filepath=src)
else: bpy.ops.import_scene.gltf(filepath=src)
o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
me = o.data; mw = o.matrix_world; n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
H = max(c.z for c in co) - min(c.z for c in co); zmin0 = min(c.z for c in co)
_band = [c for c in co if c.z > zmin0 + 0.72 * H]
_ex = max(c.x for c in _band) - min(c.x for c in _band)
_ey = max(c.y for c in _band) - min(c.y for c in _band)
LR = "Y" if _ey > _ex else "X"
print("CALIB LR=%s (肩高带 Xext=%.3f Yext=%.3f)" % (LR, _ex, _ey))
def LRC(p):
    return p.y if LR == "Y" else p.x

bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen = set(); isl = []
for f in bm.faces:
    if f.index in seen: continue
    st = [f]; seen.add(f.index); fs = [f.index]
    while st:
        c = st.pop()
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen: seen.add(nf.index); st.append(nf); fs.append(nf.index)
    isl.append(sorted({vi for fi in fs for vi in me.polygons[fi].vertices}))
bm.free()

def stat(vs):
    zs = [co[i].z for i in vs]; xs = [co[i].x for i in vs]; ys = [co[i].y for i in vs]
    rs = [math.hypot(co[i].x - cx, co[i].y - cy) for i in vs]
    b = len({int((math.atan2(co[i].y - cy, co[i].x - cx) + math.pi) / (2 * math.pi) * 36) % 36 for i in vs})
    return min(zs), max(zs), sum(xs) / len(xs), sum(ys) / len(ys), max(rs), b

# 腿：竖筒状、z 低、横向跨过中心（这件的两条腿并得很近，用整筒 + 按 x 分左右）
legV = set(); ztop = 0.0; xlo = 9.0; xhi = -9.0
for vs in isl:
    if len(vs) < 300: continue
    zs = [co[i].z for i in vs]; xs = [co[i].x for i in vs]
    z0, z1 = min(zs), max(zs)
    rm_ = max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs)
    # 腿＝细长筒：横向半径 <0.13 且顶不高于裙上缘；允许上下腿被接缝拆成多岛
    if rm_ < 0.13 and z1 <= 0.65 and (min(xs) - cx) < 0.01 < (max(xs) - cx):
        legV |= set(vs); ztop = max(ztop, z1)
        xlo = min(xlo, min(xs)); xhi = max(xhi, max(xs))
if not legV:
    print("LEG_NOT_FOUND"); sys.exit(1)
print("LEGTUBE n=%d z1=%.3f x[%.3f,%.3f]" % (len(legV), ztop, xlo, xhi))

SR = 0.12
grp = []
for vs in isl:
    if len(vs) < 300: continue
    z0, z1, mx, my, rm, b = stat(vs)
    if z0 > 0.38 and z1 <= ZCAP and rm >= SR: grp.append(vs)
skirtV = {i for vs in grp for i in vs}
zs = [co[i].z for i in skirtV]
print("SKIRTGROUP islands=%d verts=%d z %.2f-%.2f" % (len(grp), len(skirtV), min(zs), max(zs)))

# ---- 骨架 ----
hipx = {"L": xhi - 0.018, "R": xlo + 0.018}   # 沿「腿筒横向」分左右
hipy = sum(co[i].y for i in legV) / len(legV)
hipz = HIPZ if HIPZ else ztop
hip = [(hipx["L"], hipy, hipz), (hipx["R"], hipy, hipz)]
print("HIP L(%.3f,%.3f,%.3f) R(%.3f,%.3f,%.3f)" % (hip[0] + hip[1]))
pc = Vector(((hip[0][0] + hip[1][0]) / 2, (hip[0][1] + hip[1][1]) / 2, (hip[0][2] + hip[1][2]) / 2))

ad = bpy.data.armatures.new("SKEL_MIN"); ao = bpy.data.objects.new("SKEL_MIN", ad)
bpy.context.scene.collection.objects.link(ao)
bpy.context.view_layer.objects.active = ao
bpy.ops.object.mode_set(mode="EDIT")
eb = ad.edit_bones

pel = new_bone(eb, "DEF-pelvis", (pc.x, pc.y, pc.z), (pc.x, pc.y, pc.z + 0.05))
for i, side in enumerate("LR"):
    h = Vector(hip[i])
    new_bone(eb, "DEF-pelvis." + side, (pc.x, pc.y, pc.z), h, pel)
    new_bone(eb, "DEF-thigh." + side, h, Vector((h.x, h.y, h.z - 0.20)), pel)
    if SKB:
        new_bone(eb, "DEF-skirt." + side, h, Vector((h.x, h.y, h.z - 0.20)), pel)
bpy.ops.object.mode_set(mode="OBJECT")
print("BONES", [b.name for b in ad.bones])

# ---- 父子关系 + 权重 ----
o.parent = ao
mod = o.modifiers.new("Armature", "ARMATURE"); mod.object = ao
GN = ["DEF-pelvis", "DEF-pelvis.L", "DEF-pelvis.R", "DEF-thigh.L", "DEF-thigh.R"]
if SKB: GN += ["DEF-skirt.L", "DEF-skirt.R"]
G = {nm: o.vertex_groups.new(name=nm) for nm in GN}
DRV = {"L": "DEF-skirt.L" if SKB else "DEF-thigh.L", "R": "DEF-skirt.R" if SKB else "DEF-thigh.R"}

zlo = min(co[i].z for i in skirtV); zhi = max(co[i].z for i in skirtV)
for i in skirtV:
    x = LRC(co[i]) - LRC(pc); z = co[i].z
    wl = max(0.0, min(1.0, (x + BAND) / (2 * BAND)))     # 1=左 0=右
    wp = max(0.0, min(1.0, (z - (zhi - WPZ)) / WPZ))     # 腰口渐变为骨盆
    G["DEF-pelvis.L"].add([i], wl * wp, "REPLACE")
    G["DEF-pelvis.R"].add([i], (1 - wl) * wp, "REPLACE")
    G[DRV["L"]].add([i], wl * (1 - wp), "REPLACE")
    G[DRV["R"]].add([i], (1 - wl) * (1 - wp), "REPLACE")
nl = nr = 0
above = 0
for i in legV:
    if i in skirtV: continue
    if co[i].z > hipz:   # 腿壳越过髋高的那部分（v9 腿壳一直长到 z0.62）归骨盆，否则抬腿会把髋带走
        G["DEF-pelvis"].add([i], 1.0, "REPLACE"); above += 1; continue
    if LRC(co[i]) >= LRC(pc): G["DEF-thigh.L"].add([i], 1.0, "REPLACE"); nl += 1
    else: G["DEF-thigh.R"].add([i], 1.0, "REPLACE"); nr += 1
print("WEIGHTS skirt=%d legs=%d/%d above_hip→pelvis=%d" % (len(skirtV), nl, nr, above))
if FILLBODY:
    rest = [i for i in range(n) if i not in skirtV and i not in legV]
    G["DEF-pelvis"].add(rest, 1.0, "REPLACE")
    print("FILLBODY pelvis=%d (躯干/头发等刚性跟随骨盆，避免抬腿时假分离)" % len(rest))

bpy.ops.export_scene.gltf(filepath=outg, export_format="GLB", use_selection=False, export_animations=False)
print("OUT", outg)
