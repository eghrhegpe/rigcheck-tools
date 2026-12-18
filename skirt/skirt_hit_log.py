"""裙摆碰撞日志：把「穿模 198 对」翻译成「哪一簇、撞到哪根骨、哪个面、多深」。

游戏向输出：按「帧 / 簇 / 部位」组织，一簇一行，带深度、顶点数、质心、朝向。
同时可选染色渲染：穿透顶点按目标骨上色（红=左大腿 绿=右大腿 蓝=骨盆 黄=膝盖 紫=小腿）。

用法：blender -b -P _rigcheck/skirt_hit_log.py -- <glb> <zcap> <outdir> [TAG=x] [DEG=60] [COLOR=1]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import rigcheck_util as ru
from core.geom import seg_dist as dseg
import bpy, sys, math, os, bmesh
from collections import Counter, defaultdict
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

argv = sys.argv[sys.argv.index("--") + 1:]
glb, zcap, outd = argv[0], float(argv[1]), argv[2]
def arg(k, d):
    return ru.cliop(argv, k, d, eq=True)
tag = arg("TAG", "x")
DEG = arg("DEG", 60)
COLOR = arg("COLOR", 0)
ARMS = arg("ARMS", "A")
ACT = arg("ACT", "")      # 播放指定 action（如 idle / walk_cycle）
ACTF = arg("ACTF", 1)   # A=资产原姿态(垂手) T=抬到水平做对照
RMIN = arg("RMIN", 0.115)
ZLOW = arg("ZLOW", 0.25)
RL = arg("RL", 0.0)   # 0=全身体面（推荐）；>0 会按骨距裁掉臀部外皮，产生假深度

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
body = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = body.data
mw = body.matrix_world
gn = {g.index: g.name for g in body.vertex_groups}
n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
cx = sum(c.x for c in co) / n
cy = sum(c.y for c in co) / n
zmin = min(c.z for c in co)
H = max(c.z for c in co) - zmin
top1 = [None] * n
for v in me.vertices:
    gs = list(v.groups)
    if gs:
        top1[v.index] = gn[max(gs, key=lambda g: g.weight).group]

bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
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
    isl.append(sorted({vi for fi in fs for vi in me.polygons[fi].vertices}))
bm.free()
ACC = ("DEF-pelvis", "DEF-thigh", "DEF-spine")
GROUP = arg("GROUP", 0)
SR = arg("SR", 0.12)
cand = []
for vs in isl:
    if len(vs) < 200: continue
    zs = [co[i].z for i in vs]
    if min(zs) < ZLOW or max(zs) > zcap or (max(zs) - min(zs)) < 0.10: continue
    if max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs) < RMIN: continue
    bins = len({int((math.atan2(co[i].y - cy, co[i].x - cx) + math.pi) / (2 * math.pi) * 36) % 36 for i in vs})
    if bins < 18: continue
    if Counter((top1[i] or "-").split(".")[0] for i in vs).most_common(1)[0][0] not in ACC: continue
    cand.append((len(vs), vs, bins))
if GROUP:
    grp = [vs for vs in isl if len(vs) >= 300
           and min(co[i].z for i in vs) > 0.38 and max(co[i].z for i in vs) <= zcap
           and max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs) >= SR]
    skirtV = {i for vs in grp for i in vs}
    SB = len({int((math.atan2(co[i].y - cy, co[i].x - cx) + math.pi) / (2 * math.pi) * 36) % 36 for i in skirtV})
    print("SKIRTGROUP islands=%d verts=%d" % (len(grp), len(skirtV)))
    cand = [(len(skirtV), list(skirtV), SB)]
cand.sort(key=lambda t: -t[0])
skirtV, SB = set(cand[0][1]), cand[0][2]
print("SKIRT %s n=%d bins=%d z %.2f-%.2f H=%.3f" %
      (tag, len(skirtV), SB, min(co[i].z for i in skirtV), max(co[i].z for i in skirtV), H))

# ---- 目标骨段（全身体）与中文名 ----
CN = {"DEF-thigh.L": "左大腿", "DEF-thigh.R": "右大腿", "DEF-shin.L": "左小腿",
      "DEF-shin.R": "右小腿", "DEF-pelvis.L": "骨盆左", "DEF-pelvis.R": "骨盆右",
      "DEF-pelvis": "骨盆", "DEF-spine": "腰椎", "DEF-foot.L": "左脚", "DEF-foot.R": "右脚"}
AX = []
for b in arm.data.bones:
    if b.name in CN:
        AX.append((b.name, mw @ b.head_local, mw @ b.tail_local))
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
if RL and RL > 0.01:
    bodyV = {i for i in range(n) if i not in skirtV and min(dseg(co[i], h, t) for _, h, t in AX) < RL}
else:
    bodyV = {i for i in range(n) if i not in skirtV}
bodyF = [p.index for p in me.polygons if all(i in bodyV for i in p.vertices)]
fs_idx = []
for p in me.polygons:
    if all(i in skirtV for i in p.vertices):
        for k in range(1, len(p.vertices) - 1):
            fs_idx.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
ft_idx = []
for fi in bodyF:
    p = me.polygons[fi]
    for k in range(1, len(p.vertices) - 1):
        ft_idx.append((p.vertices[0], p.vertices[k], p.vertices[k + 1]))
print("SETS bodyV=%d bodyF=%d skirtF=%d" % (len(bodyV), len(ft_idx), len(fs_idx)))

if ACT:
    ad = arm.animation_data or arm.animation_data_create()
    ad.action = bpy.data.actions.get(ACT)
    print("ACTION", ACT, "frames", ad.action.frame_range[:] if ad.action else None)

def setpose(deg):
    if ACT:
        bpy.context.scene.frame_set(ACTF)
        bpy.context.view_layer.update()
        return
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
        for c in pb.constraints:
            c.mute = True
    if ARMS == "T":
        for nm, sx in (("DEF-upper_arm.L", 1.0), ("DEF-upper_arm.R", -1.0)):
            pb = arm.pose.bones.get(nm)
            if not pb: continue
            M = pb.matrix.copy()
            head = M.to_translation()
            v = (M.to_3x3() @ Vector((0, 1, 0))).normalized() * pb.bone.length
            des = Vector((sx, 0, 0)).normalized() * pb.bone.length
            R = v.rotation_difference(des).to_matrix().to_4x4()
            pb.matrix = Matrix.Translation(head) @ R @ Matrix.Translation(-head) @ M
            bpy.context.view_layer.update()
    t = arm.pose.bones.get("DEF-thigh.L")
    if t:
        t.rotation_mode = "XYZ"; t.rotation_euler = (math.radians(deg), 0, 0)
    bpy.context.view_layer.update()

def frame(deg):
    setpose(deg)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = body.evaluated_get(dg)
    m = ev.to_mesh()
    mw2 = ev.matrix_world
    vs = [mw2 @ v.co.copy() for v in m.vertices]
    V = []; T = []
    for it in ft_idx:
        b = len(V); V.extend([tuple(vs[i]) for i in it])
        for k in range(1, len(it) - 1): T.append((b, b + k, b + k + 1))
    bvh = BVHTree.FromPolygons(V, T, all_triangles=True)
    faceGroup = {}
    for k, fi in enumerate(bodyF):
        p = me.polygons[fi]
        cnt = Counter(top1[v] for v in p.vertices if top1[v])
        faceGroup[k] = cnt.most_common(1)[0][0] if cnt else "?"
    hits = {}
    for i in skirtV:
        loc, nor, idx, _ = bvh.find_nearest(vs[i])
        if loc is None: continue
        s = (vs[i] - loc).dot(nor)
        if s >= -1e-4: continue
        bone = faceGroup.get(idx, "?")
        hits[i] = (bone, -s, vs[i].copy(), Vector(nor))
    ev.to_mesh_clear()
    return hits

HX = sorted(abs(c.x) for c in co)
X60 = HX[int(len(HX) * 0.60)]

def region(p, bone):
    """绝对位置判前后内外：y 小于质心=前；|x| 超过 60 分位=外。"""
    lat = "外" if abs(p.x - cx) > X60 else "内"
    fb = "前" if p.y < cy else "后"
    return fb + lat

def clusters(hits):
    adj = defaultdict(set)
    for e in me.edges:
        a, b = e.vertices
        if a in hits and b in hits:
            adj[a].add(b); adj[b].add(a)
    seen = set(); out = []
    for v in hits:
        if v in seen: continue
        st = [v]; seen.add(v); grp = [v]
        while st:
            c = st.pop()
            for o in adj[c]:
                if o not in seen:
                    seen.add(o); st.append(o); grp.append(o)
        out.append(grp)
    out.sort(key=lambda g: -max(hits[i][1] for i in g))
    return out

lines = []
lines.append("=" * 78)
lines.append("裙摆碰撞日志  %s   裙岛 %d 顶点 / 环向 %d/36 bins" % (tag, len(skirtV), SB))
lines.append("=" * 78)
for deg in (0, DEG):
    hits = frame(deg)
    cl = clusters(hits)
    tot = len(hits)
    mx = max((h[1] for h in hits.values()), default=0.0) * 1000
    lines.append("")
    lines.append("[FRAME %03d | %s | 抬腿 %d°]  命中顶点 %d   簇 %d   最深 %.1fmm" %
                 (deg, "静息" if deg == 0 else "姿态", deg, tot, len(cl), mx))
    for k, g in enumerate(cl[:8]):
        main = Counter((hits[i][0], region(hits[i][2], hits[i][0])) for i in g).most_common(1)[0][0]
        dmx = max(hits[i][1] for i in g) * 1000
        cav = Vector((0, 0, 0))
        for i in g: cav += hits[i][2]
        cav /= len(g)
        lines.append("  簇#%d  %-10s %-4s  %3d 顶点  最深 %5.1fmm  质心 (x%+.3f y%+.3f z%.3f)  %s" %
                     (k + 1, CN.get(main[0], main[0]), main[1], len(g), dmx,
                      cav.x - cx, cav.y - cy, cav.z, "★主簇" if k == 0 else ""))
    if len(cl) > 8: lines.append("  …… 另有 %d 簇" % (len(cl) - 8))
    cnt = Counter(CN.get(h[0], h[0]) for h in hits.values())
    lines.append("  部位合计：%s" % "  ".join("%s×%d" % (a, b) for a, b in cnt.most_common()))

txt = "\n".join(lines)
print(txt)
with open(os.path.join(outd, "hlog_%s.txt" % tag), "w", encoding="utf-8") as _wf_out:
    _wf_out.write(txt + "\n")

# 导出命中顶点明细，供外部画「碰撞地图」
with open(os.path.join(outd, "hits_%s.csv" % tag), "w", encoding="utf-8") as f:
    f.write("x,y,z,depth_mm,bone,region\n")
    for deg2 in (0, DEG):
        hh = frame(deg2)
        for i, (bone, dep, p, nor) in hh.items():
            f.write("%.5f,%.5f,%.5f,%.2f,%s,%s,%d\n" %
                    (p.x - cx, p.y - cy, p.z, dep * 1000, bone, region(p, bone), deg2))
print("CSV", os.path.join(outd, "hits_%s.csv" % tag))

if COLOR:
    hits = frame(DEG)
    COL = {"DEF-thigh.L": (0.85, 0.15, 0.15), "DEF-thigh.R": (0.15, 0.70, 0.25),
           "DEF-shin.L": (0.95, 0.75, 0.10), "DEF-shin.R": (0.70, 0.45, 0.05),
           "DEF-pelvis.L": (0.15, 0.35, 0.85), "DEF-pelvis.R": (0.10, 0.55, 0.95),
           "DEF-pelvis": (0.15, 0.35, 0.85), "DEF-spine": (0.55, 0.25, 0.75),
           "DEF-foot.L": (0.9, 0.4, 0.8), "DEF-foot.R": (0.6, 0.2, 0.6)}
    ca = me.color_attributes.new(name="hit", type="BYTE_COLOR", domain="CORNER")
    me.color_attributes.active_color = ca
    for p in me.polygons:
        col = (0.80, 0.79, 0.77)
        for v in p.vertices:
            if v in hits:
                col = COL.get(hits[v][0], (0.1, 0.1, 0.1)); break
        for li in p.loop_indices:
            ca.data[li].color = (col[0], col[1], col[2], 1.0)
    scn = bpy.context.scene
    scn.render.engine = "BLENDER_WORKBENCH"
    scn.display.shading.light = "STUDIO"
    scn.display.shading.color_type = "VERTEX"
    scn.display.shading.show_shadows = True
    scn.render.resolution_x = 720; scn.render.resolution_y = 900
    scn.world = bpy.data.worlds.new("W") if not scn.world else scn.world
    scn.world.color = (1, 1, 1)
    cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd)
    scn.collection.objects.link(cam); scn.camera = cam
    cd.type = "ORTHO"; cd.ortho_scale = 0.62
    xs = [c.x for c in co]; ys = [c.y for c in co]; zs = [c.z for c in co]
    mx2, my2 = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    mz2 = (min(co[i].z for i in skirtV) + max(co[i].z for i in skirtV)) / 2
    for deg2 in (0, DEG):
        hh = frame(deg2)
        ca2 = me.color_attributes.active_color
        for p in me.polygons:
            col = (0.80, 0.79, 0.77)
            for v in p.vertices:
                if v in hh:
                    col = COL.get(hh[v][0], (0.1, 0.1, 0.1)); break
            for li in p.loop_indices:
                ca2.data[li].color = (col[0], col[1], col[2], 1.0)
        for nm, ang in (("side", 0.0), ("front", -1.45)):
            cam.location = (mx2 + 3 * math.cos(ang), my2 + 3 * math.sin(ang), mz2)
            cam.rotation_euler = (Vector((mx2, my2, mz2)) - Vector(cam.location)).to_track_quat("-Z", "Y").to_euler()
            scn.render.filepath = os.path.join(outd, "hit_%s_%d_%s.png" % (tag, deg2, nm))
            bpy.ops.render.render(write_still=True)
        scn.display.shading.show_xray = True
        scn.display.shading.xray_alpha = 0.25
        for nm, ang in (("sidex", 0.0), ("frontx", -1.45)):
            cam.location = (mx2 + 3 * math.cos(ang), my2 + 3 * math.sin(ang), mz2)
            cam.rotation_euler = (Vector((mx2, my2, mz2)) - Vector(cam.location)).to_track_quat("-Z", "Y").to_euler()
            scn.render.filepath = os.path.join(outd, "hit_%s_%d_%s.png" % (tag, deg2, nm))
            bpy.ops.render.render(write_still=True)
        scn.display.shading.show_xray = False
    print("SHOT", outd)
