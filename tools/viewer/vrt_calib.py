"""每资产夹具标定 + VRT 出图：自动判左右轴/朝向/踢腿轴，再按自适应相机渲染。

判据：
- 左右轴 = 肩高处水平包围盒更长的那条轴（T 姿手臂撑开的轴）；
- 朝向 = 脚（最低 6% 高度）相对腿重心的偏移方向，脚趾指前；
- 踢腿 = 绕左右轴转 thigh，符号取「脚尖往朝向方向抬」。

用法：blender -b -P _rigcheck/vrt_calib.py -- <glb> <zcap> <outdir> TAG=x [SR=0.12] [GROUP=1] [DEG=60]
"""
import bpy, os, sys, math, os, bmesh
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402
from core.view_cam import aim_at  # noqa: E402
from core.bmesh_islands import bm_face_islands  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402
from collections import Counter
from mathutils import Vector, Matrix
from mathutils.bvhtree import BVHTree

argv = _argv()
glb, zcap, outd = argv[0], float(argv[1]), argv[2]
def arg(k, d):
    import os as _o, sys as _s
    _s.path.insert(0, _o.path.dirname(_o.path.dirname(_o.path.dirname(_o.path.abspath(__file__)))))
    from core.cli import opt
    return opt(argv, k, d, eq=True)
TAG = arg("TAG", "x"); SR = arg("SR", 0.12); GROUP = arg("GROUP", 1); DEG = arg("DEG", 60)
MK = arg("MK", 1)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = ([o for o in bpy.data.objects if o.type == "ARMATURE"] or [None])[0]
body = pick_biggest_mesh([o for o in bpy.data.objects if o.type == "MESH"])
me = body.data; mw = body.matrix_world; n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
zs = [c.z for c in co]; H = max(zs) - min(zs); z0 = min(zs)
gn = group_name_map(body)
top1 = [None] * n
for v in me.vertices:
    gs = list(v.groups)
    if gs: top1[v.index] = gn[max(gs, key=lambda g: g.weight).group]

# ---- 左右轴 / 朝向 ----
band = [c for c in co if c.z > z0 + 0.72 * H]          # 肩高带
ex = max(c.x for c in band) - min(c.x for c in band)
ey = max(c.y for c in band) - min(c.y for c in band)
LR = "Y" if ey > ex else "X"
FW = "X" if LR == "Y" else "Y"
foot = [c for c in co if c.z < z0 + 0.06 * H]
legb = [c for c in co if z0 + 0.10 * H < c.z < z0 + 0.40 * H]
def comp(c, ax): return c.x if ax == "X" else c.y
fc = sum(comp(c, FW) for c in foot) / len(foot)
lc = sum(comp(c, FW) for c in legb) / len(legb)
fsign = 1.0 if fc > lc else -1.0
print("CALIB %s LR=%s(ext %.3f) FW=%s sign%+.0f (foot %.3f vs leg %.3f) H=%.3f" %
      (TAG, LR, max(ex, ey), FW, fsign, fc, lc, H))

# ---- 裙群体 ----
bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
isl = []
for faces in bm_face_islands(bm):
    fs = [f.index for f in faces]
    isl.append(sorted({vi for fi in fs for vi in me.polygons[fi].vertices}))
bm.free()
if GROUP:
    skirtV = {i for vs in isl if len(vs) >= 300
              and min(co[i].z for i in vs) > 0.38 and max(co[i].z for i in vs) <= zcap
              and max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs) >= SR for i in vs}
else:
    c2 = []
    for vs in isl:
        if len(vs) < 200: continue
        zs2 = [co[i].z for i in vs]
        if min(zs2) < 0.25 or max(zs2) > zcap or (max(zs2) - min(zs2)) < 0.10: continue
        if max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs) < SR: continue
        b = len({int((math.atan2(co[i].y - cy, co[i].x - cx) + math.pi) / (2 * math.pi) * 36) % 36 for i in vs})
        if b < 18: continue
        if Counter((top1[i] or "-").split(".")[0] for i in vs).most_common(1)[0][0] not in ("DEF-pelvis", "DEF-thigh", "DEF-spine"): continue
        c2.append((len(vs), vs))
    c2.sort(key=lambda t: -t[0]); skirtV = set(c2[0][1])
print("SKIRT %s n=%d z %.2f-%.2f" % (TAG, len(skirtV), min(co[i].z for i in skirtV), max(co[i].z for i in skirtV)))

# ---- 姿态 ----
SK = float(os.environ.get("SK", "0"))
SKZ = float(os.environ.get("SKZ", "0"))

def setkick(deg):
    if arm is None: return
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    if deg:
        pb = arm.pose.bones.get("DEF-thigh.L")
        if pb:
            Mw = arm.matrix_world @ pb.matrix
            hw = Mw.to_translation()
            ax = Vector((1, 0, 0)) if LR == "X" else Vector((0, 1, 0))
            R = Matrix.Rotation(math.radians(deg) * fsign, 4, ax)
            nw = Matrix.Translation(hw) @ R @ Matrix.Translation(-hw) @ Mw
            pb.matrix = arm.matrix_world.inverted() @ nw
        if SK:
            for side in "LR":
                sb = arm.pose.bones.get("DEF-skirt." + side)
                if not sb: continue
                Mw = arm.matrix_world @ sb.matrix
                hw = Mw.to_translation()
                if SKZ: hw = Vector((hw.x, hw.y, SKZ))
                R = Matrix.Rotation(math.radians(deg) * fsign * SK, 4, ax)
                nw = Matrix.Translation(hw) @ R @ Matrix.Translation(-hw) @ Mw
                sb.matrix = arm.matrix_world.inverted() @ nw
    bpy.context.view_layer.update()

def hits_of():
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body.evaluated_get(dg); m2 = ev.to_mesh(); mw2 = ev.matrix_world
    vs = [mw2 @ v.co.copy() for v in m2.vertices]
    Vb = []; Tb = []; mp = {}
    for i in range(len(vs)):
        if i in skirtV: continue
        mp[i] = len(Vb); Vb.append(vs[i][:])
    for p in ev.data.polygons:
        if all(i in skirtV for i in p.vertices): continue
        idx = [mp[i] for i in p.vertices if i in mp]
        for k in range(1, len(idx) - 1): Tb.append((idx[0], idx[k], idx[k + 1]))
    bvh = BVHTree.FromPolygons(Vb, Tb, all_triangles=True)
    out = {}
    for i in skirtV:
        loc, nor, fi, _ = bvh.find_nearest(vs[i])
        if loc is None: continue
        s = (vs[i] - loc).dot(nor)
        if s < -1e-4: out[i] = -s * 1000
    ev.to_mesh_clear()
    return out, vs

# ---- 渲染 ----
scn = bpy.context.scene
scn.render.engine = "BLENDER_WORKBENCH"
scn.display.shading.light = "STUDIO"; scn.display.shading.color_type = "VERTEX"
scn.display.shading.show_shadows = True; scn.display.shading.show_cavity = True
scn.render.resolution_x = 640; scn.render.resolution_y = 820
scn.world = bpy.data.worlds.new("W"); scn.world.color = (1, 1, 1)
ca = me.color_attributes.new(name="vrt", type="BYTE_COLOR", domain="CORNER")
me.color_attributes.active_color = ca
cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd)
scn.collection.objects.link(cam); scn.camera = cam; cd.type = "ORTHO"
xs = [c.x for c in co]; ys = [c.y for c in co]
mx2 = (min(xs) + max(xs)) / 2; my2 = (min(ys) + max(ys)) / 2
mz2 = (min(co[i].z for i in skirtV) + max(co[i].z for i in skirtV)) / 2
cd.ortho_scale = 0.46
tgt = Vector((mx2, my2, mz2))
for deg in (0, DEG):
    setkick(deg)
    hh, vs = hits_of()
    for p in me.polygons:
        isk = all(v in skirtV for v in p.vertices)
        h = max([hh[v] for v in p.vertices if v in hh], default=0)
        col = (0.90, 0.12, 0.12) if (isk and h > 0) else ((0.55, 0.68, 0.90) if isk else (0.87, 0.86, 0.83))
        for li in p.loop_indices: ca.data[li].color = (col[0], col[1], col[2], 1.0)
    for nm in ("front", "side"):
        if nm == "front":
            d = (Vector((1, 0, 0)) if FW == "X" else Vector((0, 1, 0))) * fsign
        else:
            d = Vector((1, 0, 0)) if LR == "X" else Vector((0, 1, 0))
        cam.location = tgt + d * 3.0 + Vector((0, 0, 0.10))
        aim_at(cam, tgt)
        scn.render.filepath = os.path.join(outd, "vrt_%s_%d_%s.png" % (TAG, deg, nm))
        bpy.ops.render.render(write_still=True)
    if arm:
        pb = arm.pose.bones.get("DEF-thigh.L")
        if pb:
            tw = (arm.matrix_world @ pb.matrix).to_translation()
            fpos = comp(type("P", (), {"x": tw.x, "y": tw.y})(), FW)
            print("KICKCHECK deg=%d thigh_head_%s=%+.3f (静止时约 %+.3f)" % (deg, FW, fpos, lc))
    print("FRAME %s %3ddeg  hits=%d max=%.1f" % (TAG, deg, len(hh), max(hh.values(), default=0)))
print("SHOT", outd)
