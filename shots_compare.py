# -*- coding: utf-8 -*-
"""shots_compare.py — 同机位「静息 / 现状 / 预期」三态对照图，把超线边画成实体

    blender -b x.blend -P _rigcheck/shots_compare.py -- \
        --outdir DIR --tag f14_spine --pose "DEF-spine:X:-45" \
        [--view side|front|q34|both|"q34,side"] [--dist 0.72] [--res 1100] \
        [--lens 50] [--elev 10] [--floor 0] [--ortho 1] \
        [--preview "skirt_09:z:0.500:0.612"] [--anim 0] [--gate 9] [--red 18]

为什么要有这个工具（2026-12-09 教训）：以前 `stress_shot` 只「摆骨→拍照」，22mm 的边拉伸
在 1000px 全身图上不到 2px，肉眼看不见，读数只躺在 deform.json 里 → 人和评审都以为没事。
这里把两态逐边长度差算出来，超过 gate 的边在**变形后的真实位置**挂一根染色细管
（红 >2×gate、橙 >gate），相机/焦距/灯光全锁，前后可比。

口径：mm 增量、gate=9mm（bindgate 同），2×gate=18mm 记尖峰。判词由 edge_metrics 出，
图与数字必须成对（见 edge_metrics.caption），禁止「看图估」。

取景：默认 **50mm 透视 + 10cm 棋盘地面**（V3.1，2026-12-09 用户反馈「看不清楚远近关系」：
正交图把前后压成一张纸，地面与投影是最省事的深度线索）。`--ortho 1` 回旧口径；
`--dist` 直接给摄距（腰特写 0.7m 量级），`q34` 为俯 10°/方位 52° 的四分之三视角。

`--preview obj:axis:lo:hi[:cuts]`：对某件在带状区域加环线（subdivide，权重插值）当
「预期修复」的拓扑代理，产物只用于方向验证，文件名带 expected_，**不进交付台账**。
"""
import bpy, bmesh, os, sys, json, math
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from pose import pose_util
import edge_metrics as em
from shot import shot_framing as SF
from core.weight import ensure_group  # noqa: E402

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def kv(k, d=""): return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d
def flag(k): return ("--" + k) in argv

outdir = kv("outdir", "/tmp/shots_compare")
tag = kv("tag", "cmp")
poses = [p for p in kv("pose", "").split(";") if p.strip()]
vraw = kv("view", "side")
views = ["side", "front"] if vraw == "both" else [v.strip() for v in vraw.split(",") if v.strip()]
res = int(kv("res", "960"))
scale = float(kv("scale", "0"))   # 0=按静息包围盒自动取景（三态同框）
gate = float(kv("gate", "9.0"))
tube_mm = float(kv("tube-mm", "5.0"))     # 高亮管半径；2.2mm 在 960px 下只有 0.7px，图上几乎看不见
red = float(kv("red", "18.0"))
anim = kv("anim", "0") == "1"
alpha_bg = kv("alpha", "0") == "1"        # 透明背景出图：给 shot_report 用 alpha 通道自动裁主体
lens = float(kv("lens", "50"))     # 透视焦段：50mm 接近人眼，远近关系比正交好读
elev = float(kv("elev", "10"))     # 相机俯角（度）：给地面与投影留位置
dist = float(kv("dist", "0"))      # 0=按包围盒自动推距离
ortho = kv("ortho", "0") == "1"
floor_on = kv("floor", "1") == "1"
stereo = kv("stereo", "0") == "1"   # 微动视差对：同机位横移 ±sep，出 L/R 供立体/抖动观看
sep = float(kv("sep", "3.0"))
mutes = [x.strip() for x in kv("mute", "").split(",") if x.strip()]  # 连链静音：子和孙的 COPY_TRANSFORMS 不静音就继承不到父的弯
chain_mute = kv("chain-mute", "1") != "0"   # 默认连链：摆 DEF 骨时子孙一起静音，弯才传得下去
baseline = kv("baseline", "rest")        # rest=REST 骨位（含绑定差）| zero=全骨清零姿势（P0 台账口径）
glb = kv("glb", "")               # 直接给 .glb：脚本内 import，不再要求先转 .blend
de_stiff = int(kv("de-stiff", "0"))      # 解硬绑：跨腰件权重扩散 N 轮（α=.5、限4、归一化、不加环）
mode = kv("mode", "local")   # local=骨局部欧拉（与 deform/bindgate 探针同口径）| world=pose_util 世界轴
preview = kv("preview", "")
shade = kv("shade", "texture")            # texture|clay|wire：看形/看边/看穿，别靠贴图猜
hides = [x.strip() for x in kv("hide", "").split(",") if x.strip()]  # 前缀：隔离件名查归属
heal = int(kv("heal-smooth", "0"))        # 跨腰权重愈合轮数：0=关，通用修法不认具体件名
sg = int(kv("skirt-grad", "0"))           # 裙摆按高度渐变：把腰/胸权重沿身高让给裙骨，不认件名
psmooth = int(kv("preview-smooth", "3"))   # 环线代理的权重平滑轮数：只加环不平滑读数不变
os.makedirs(outdir, exist_ok=True)

if glb:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    print("IMPORT_GLB %s" % glb, file=sys.stderr)
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE" and any(
    b.name.startswith("DEF-") for b in o.pose.bones))
if not anim and arm.animation_data:
    arm.animation_data.action = None
    for t in arm.animation_data.nla_tracks:
        t.mute = True
    print("MUTED action/NLA")

for _pref in hides:                    # 隔离：先藏再数，读数只算看得见的件
    _n = 0
    for o in bpy.data.objects:
        if o.type == "MESH" and o.name.startswith(_pref):
            o.hide_render = True
            _n += 1
    print("HIDDEN %s：%d 件" % (_pref, _n), file=sys.stderr)
meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 0 and not o.hide_render]
print("MESHES", len(meshes), "VERTS", sum(len(o.data.vertices) for o in meshes))

def _bone_cls(n):
    """只分会影响腰胯的四段；其余归 other，不割。"""
    if n in ("spine", "DEF-spine", "DEF-spine.001"):
        return "waist"
    if n.startswith("DEF-spine") or n == "spine":
        return "chest"
    if "skirt" in n or "cloth" in n:
        return "skirt"
    if "thigh" in n or "shin" in n or "foot" in n or "toe" in n:
        return "leg"
    return "other"

def _wdict(v):
    return {g.group: g.weight for g in v.groups if g.weight > 0.02}

def _wdist(a, b):
    keys = set(a) | set(b)
    return 0.5 * sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys)

if sg > 0:                                 # 通用：髋线→摆底，脊柱权重按高度线性让给裙/腿
    _arm0 = None
    for _o0 in meshes:
        for _m0 in _o0.modifiers:
            if _m0.type == "ARMATURE" and _m0.object:
                _arm0 = _m0.object
    if _arm0:
        _zhip = (_arm0.matrix_world @ _arm0.data.bones["DEF-spine"].head_local).z
        _zlow = min((_arm0.matrix_world @ _arm0.data.bones[n].tail_local).z
                    for n in _arm0.data.bones.keys() if n.startswith("DEF-skirt")) if any(
                        n.startswith("DEF-skirt") for n in _arm0.data.bones.keys()) else _zhip - 0.3
        _grad = 0
        for o in meshes:
            _me = o.data
            _gcls = {g.index: _bone_cls(g.name) for g in o.vertex_groups}
            _kig = ensure_group(o, "DEF-skirt")
            _seen = {c for c in _gcls.values() if c in ("waist", "chest", "skirt", "leg")}
            _seen |= {_bone_cls(g.name) for g in o.vertex_groups if _bone_cls(g.name) in ("waist", "chest", "skirt", "leg")}
            if len(_seen) < 2:
                continue
            for v in _me.vertices:
                _z = (o.matrix_world @ v.co).z
                if _z >= _zhip:
                    continue
                _t = max(0.0, min(1.0, (_z - _zlow) / max(1e-6, (_zhip - _zlow))))
                _sp, _lo = {}, {}
                for ge in v.groups:
                    _c = _gcls.get(ge.group)
                    if _c in ("waist", "chest"):
                        _sp[ge.group] = _sp.get(ge.group, 0.0) + ge.weight
                    elif _c in ("skirt", "leg"):
                        _lo[ge.group] = _lo.get(ge.group, 0.0) + ge.weight
                if not _sp:
                    continue
                for g in o.vertex_groups:
                    g.remove([v.index])
                for gi, w in _sp.items():
                    o.vertex_groups[gi].add([v.index], w * _t, "REPLACE")
                _low_sum = sum(_lo.values())
                if _low_sum > 1e-4:
                    for gi, w in _lo.items():
                        o.vertex_groups[gi].add([v.index], w + (1.0 - _t) * (w / _low_sum), "REPLACE")
                else:
                    _kig.add([v.index], 1.0 - _t, "REPLACE")
                _grad += 1
        print("SKIRT_GRAD %d 顶点：髋 %.3f→摆 %.3f 线性让权" % (_grad, _zhip, _zlow), file=sys.stderr)

if de_stiff > 0:
    heal = de_stiff                          # 同一实现，--de-stiff 只开扩散、不补环
    print("DE_STIFF %d 轮" % de_stiff, file=sys.stderr)
if heal > 0:                                # 通用：跨腰件先补环（权重跳变处），再扩散
    import bmesh
    _loops = 0 if de_stiff else int(kv("heal-loops", "1"))
    _cross, _looped, _healed = 0, 0, 0
    for o in meshes:
        _me = o.data
        _gcls = {g.index: _bone_cls(g.name) for g in o.vertex_groups}
        _vcls = {}
        for v in _me.vertices:
            _best, _bw = "other", -1.0
            for ge in v.groups:
                if ge.weight > _bw:
                    _bw, _best = ge.weight, _gcls.get(ge.group, "other")
            _vcls[v.index] = _best
        _keep = {"waist", "chest", "skirt", "leg"}
        if de_stiff:                            # 解硬绑：分件资产每件可能只挂一类骨，仍要按件内混权扩
            if len({ge.group for v in _me.vertices for ge in v.groups if ge.weight > 1e-4}) < 2:
                continue
        elif len({c for c in _vcls.values() if c in _keep}) < 2:
            continue                            # 不跨腰的件不动
        _cross += 1
        if _loops > 0:                          # 只在权重跳变边补环，等价「腰线加一圈过渡」
            for _ in range(_loops):
                bm = bmesh.new(); bm.from_mesh(_me)
                dl = bm.verts.layers.deform.verify()
                _cut = []
                for e in bm.edges:
                    a, b = e.verts
                    wa = {k: w for k, w in a[dl].items() if w > 0.02}
                    wb = {k: w for k, w in b[dl].items() if w > 0.02}
                    if _wdist(wa, wb) > 0.35:
                        _cut.append(e)
                if _cut:
                    bmesh.ops.subdivide_edges(bm, edges=_cut, cuts=1, use_grid_fill=True)
                    _looped += len(_cut)
                bm.to_mesh(_me); bm.free()
                _me.update()
        _gcls = {g.index: _bone_cls(g.name) for g in o.vertex_groups}
        _adj = {v.index: [] for v in _me.vertices}
        for e in _me.edges:
            _adj[e.vertices[0]].append(e.vertices[1]); _adj[e.vertices[1]].append(e.vertices[0])
        _allv = list(range(len(_me.vertices)))
        for _ in range(heal):
            _new = {}
            for vi in _allv:
                _acc, _cn = {}, 0
                for nb in _adj[vi]:
                    for ge in _me.vertices[nb].groups:
                        _acc[ge.group] = _acc.get(ge.group, 0.0) + ge.weight
                    _cn += 1
                if not _cn:
                    continue
                _old = {ge.group: ge.weight for ge in _me.vertices[vi].groups}
                _mix = {gi: 0.5 * w for gi, w in _old.items()}
                for gi, w in _acc.items():
                    _mix[gi] = _mix.get(gi, 0.0) + 0.5 * (w / _cn)
                _top = sorted(_mix.items(), key=lambda kv2: -kv2[1])[:4]   # 与账上 4 影响对齐
                _sum = sum(w for _, w in _top) or 1.0
                _new[vi] = [(gi, w / _sum) for gi, w in _top if w > 1e-4]
            for vi, ws in _new.items():
                for g in o.vertex_groups:
                    g.remove([vi])
                for gi, w in ws:
                    o.vertex_groups[gi].add([vi], w, "REPLACE")
        _healed += len(_allv)
    print("HEAL 跨腰件 %d 件 · 补环 %d 条 · 扩散 %d 顶点 × %d 轮"
          % (_cross, _looped, _healed, heal), file=sys.stderr)

if shade == "clay":
    _m = bpy.data.materials.new("CLAY_MAT")
    _m.use_nodes = True
    _b = _m.node_tree.nodes.get("Principled BSDF")
    if _b:
        _b.inputs["Base Color"].default_value = (0.55, 0.55, 0.56, 1.0)
        _b.inputs["Roughness"].default_value = 0.62
    for o in meshes:
        o.data.materials.clear()
        o.data.materials.append(_m)
    print("SHADE CLAY %d 件" % len(meshes), file=sys.stderr)
elif shade == "bones":                 # 按主权重骨上色：看这件到底被哪根骨拖走
    def _tint(n):
        if n.startswith("DEF-spine") or n == "spine":
            return (0.85, 0.20, 0.18, 1.0)      # 红：脊柱/腰
        if "thigh" in n or "shin" in n or "foot" in n or "toe" in n:
            return (0.18, 0.62, 0.28, 1.0)      # 绿：腿
        if "upper_arm" in n or "forearm" in n or "hand" in n:
            return (0.20, 0.42, 0.85, 1.0)      # 蓝：臂
        if n.startswith("DEF-") and ("skirt" in n or "cloth" in n):
            return (0.92, 0.78, 0.20, 1.0)      # 黄：裙/布骨
        return (0.55, 0.55, 0.58, 1.0)           # 灰：其余
    _m = bpy.data.materials.new("BONE_MAT")
    _m.use_nodes = True
    _nt = _m.node_tree
    for _n in list(_nt.nodes):
        _nt.nodes.remove(_n)
    _vc = _nt.nodes.new("ShaderNodeVertexColor")
    _vc.layer_name = "BONECOL"
    _em = _nt.nodes.new("ShaderNodeEmission")
    _nt.links.new(_vc.outputs["Color"], _em.inputs["Color"])
    _out = _nt.nodes.new("ShaderNodeOutputMaterial")
    _nt.links.new(_em.outputs["Emission"], _out.inputs["Surface"])
    for o in meshes:
        _me = o.data
        _gi = {g.index: _tint(g.name) for g in o.vertex_groups}
        if "BONECOL" in _me.color_attributes:
            _me.color_attributes.remove(_me.color_attributes["BONECOL"])
        _ca = _me.color_attributes.new(name="BONECOL", type="BYTE_COLOR", domain="CORNER")
        for _v in _me.vertices:
            _best = None
            _bw = -1.0
            for _ge in _v.groups:
                if _ge.weight > _bw:
                    _bw = _ge.weight
                    _best = _gi.get(_ge.group, (0.55, 0.55, 0.58, 1.0))
            _best = _best or (0.55, 0.55, 0.58, 1.0)
        # 逐 loop 上色（link_edges 太慢，直接按 polygon 顶点索引写）
        for _poly in _me.polygons:
            for _vi in _poly.vertices:
                _vv = _me.vertices[_vi]
                _best = None
                _bw = -1.0
                for _ge in _vv.groups:
                    if _ge.weight > _bw:
                        _bw = _ge.weight
                        _best = _gi.get(_ge.group, (0.55, 0.55, 0.58, 1.0))
                _best = _best or (0.55, 0.55, 0.58, 1.0)
                for _li in _poly.loop_indices:
                    if _me.loops[_li].vertex_index == _vi:
                        _ca.data[_li].color = _best
        _me.materials.clear()
        _me.materials.append(_m)
    print("SHADE BONES %d 件（红=脊柱链 绿=腿 蓝=臂 黄=裙布 灰=未绑/其余）" % len(meshes), file=sys.stderr)
elif shade == "wire":
    for o in meshes:
        _w = o.modifiers.new("WIRE_ONLY", "WIREFRAME")
        _w.thickness = 0.0018
        _w.use_replace = True
    print("SHADE WIRE %d 件（线框替面，看边被拉到哪）" % len(meshes), file=sys.stderr)


def snap(pose):
    arm.data.pose_position = "POSE" if pose else "REST"
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for o in meshes:
        if o.hide_render:
            continue
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        mw = o.matrix_world
        out[o.name] = [tuple(mw @ v.co) for v in me.vertices]
        ev.to_mesh_clear()
    return out


def all_rows(rest, pose_c):
    rows = []
    for o in meshes:
        if o.name not in rest or o.name not in pose_c:
            continue
        edges = [(e.vertices[0], e.vertices[1]) for e in o.data.edges]
        rows += em.edge_rows(rest[o.name], pose_c[o.name], edges, o.name)
    rows.sort(key=lambda x: -x[5])
    return rows


def tubes(rows_sel, pose_c, color, name, radius=0.0022):
    sel = [em.classify(r[5], gate, red) for r in rows_sel]
    keep = [r for r, c in zip(rows_sel, sel) if c != "ok"]
    if not keep:
        return None
    verts, faces = [], []
    for r in keep:
        p1 = Vector(pose_c[r[0]][r[1]])
        p2 = Vector(pose_c[r[0]][r[2]])
        if (p2 - p1).length < 1e-6:
            continue
        d = (p2 - p1).normalized()
        up = Vector((0, 0, 1)) if abs(d.z) < 0.9 else Vector((1, 0, 0))
        u = d.cross(up).normalized() * radius
        v = d.cross(u).normalized() * radius
        base = len(verts)
        for p in (p1, p2):
            for s in (u, -u, v, -v):
                verts.append(tuple(p + s))
        for i in range(4):
            j = (i + 1) % 4
            faces.append((base + i, base + j, base + 4 + j, base + 4 + i))
        faces.append((base + 3, base + 2, base + 1, base + 0))
        faces.append((base + 4, base + 5, base + 6, base + 7))
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new(name, me)
    bpy.context.collection.objects.link(ob)
    mat = bpy.data.materials.new(name + "_m")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    if "Emission Color" in bsdf.inputs:
        bsdf.inputs["Emission Color"].default_value = (*color, 1)
        bsdf.inputs["Emission Strength"].default_value = 2.0
    me.materials.append(mat)
    return ob


# ---- 灯光 / 相机 ----
sc = bpy.context.scene
sc.render.engine = "BLENDER_EEVEE"
sc.render.resolution_x = res
sc.render.resolution_y = res
if alpha_bg:
    sc.render.film_transparent = True
    sc.render.image_settings.color_mode = "RGBA"
world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
sc.world = world
world.use_nodes = True
bg = world.node_tree.nodes.get("Background")
if bg:
    bg.inputs[0].default_value = (0.09, 0.10, 0.115, 1)
    bg.inputs[1].default_value = 1.2
for nm, loc, energy, size in (("K", (0.9, -1.1, 0.9), 60, 1.2),
                              ("F", (-1.2, -0.6, 0.6), 25, 1.6),
                              ("R", (0.2, 1.4, 0.8), 40, 1.0)):
    if nm in bpy.data.objects:
        continue
    lt = bpy.data.lights.new(nm, "AREA")
    lt.energy, lt.size = energy, size
    lo = bpy.data.objects.new(nm, lt)
    lo.location = loc
    bpy.context.collection.objects.link(lo)

cam_d = bpy.data.cameras.new("CMP")
cam_d.type = "ORTHO" if ortho else "PERSP"
cam_d.lens = lens
cam_d.ortho_scale = scale or 1.2
cam = bpy.data.objects.new("CMP", cam_d)
bpy.context.collection.objects.link(cam)
sc.camera = cam
print("CAM %s lens=%.0fmm elev=%.0f°" % (cam_d.type, lens, elev))

# 地面：棋盘格给出尺度与「脚踩在哪」，正交图最大的毛病就是没有地面参照、前后景压成一张纸
FLOOR = None
if floor_on:
    me = bpy.data.meshes.new("FLOOR")
    me.from_pydata([(-2.5, -2.5, 0), (2.5, -2.5, 0), (2.5, 2.5, 0), (-2.5, 2.5, 0)], [], [(0, 1, 2, 3)])
    me.update()
    FLOOR = bpy.data.objects.new("FLOOR", me)
    bpy.context.collection.objects.link(FLOOR)
    mat = bpy.data.materials.new("FLOOR_m")
    mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    bsdf.inputs["Roughness"].default_value = 0.92
    tex = nt.nodes.new("ShaderNodeTexChecker")   # 10cm 方格 = 尺度尺
    tex.inputs["Scale"].default_value = 10.0
    tex.inputs["Color1"].default_value = (0.30, 0.31, 0.34, 1)
    tex.inputs["Color2"].default_value = (0.24, 0.25, 0.28, 1)
    nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    me.materials.append(mat)


def frame_target(pose_c, hint):
    pts = []
    for n, cs in pose_c.items():
        if hint and hint in n:
            pts += cs[:400]
    if not pts:
        pts = [p for cs in pose_c.values() for p in cs[:60]]
    c = em.barycenter(pts)
    return Vector(c)


def bbox(pose_c):
    pts = [p for cs in pose_c.values() for p in cs]
    lo = [min(p[i] for p in pts) for i in range(3)]
    hi = [max(p[i] for p in pts) for i in range(3)]
    return lo, hi


def auto_dist(target):
    """按包围盒半径推透视距离：保证三态都在框内，且留 15% 余量。"""
    lo, hi = bbox(rest_c)
    r = max(max(hi[i] - lo[i] for i in range(3)) * 0.5,
            (Vector(hi) - Vector(lo)).length * 0.35)
    fov = 2.0 * math.atan(18.0 / lens)
    return r / math.tan(fov * 0.5) * 1.12


AZI = {"side": 90.0, "front": 0.0, "q34": 52.0}


HL_PX = {}


def shoot(tag2, target, d=0.0):
    if flag("no-shot"):
        return
    for v in views:
        base = math.radians(AZI.get(v, 90.0))
        e = math.radians(elev)
        offs = [(-sep, "L"), (sep, "R")] if stereo else [(0.0, "")]
        for off, sfx in offs:
            a = base + math.radians(off)
            dirv = Vector((math.sin(a), -math.cos(a), math.tan(e))).normalized()
            cam.location = target + dirv * (d or (dist or auto_dist(target)))
            cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
            bpy.context.view_layer.update()      # 相机位姿必须先落到矩阵，否则投影用的是旧相机
            name = "%s_%s_%s%s.png" % (tag, tag2, v, ("_" + sfx) if sfx else "")
            # 缺陷位置投影：报告图据此自动画热区，不再依赖渲染管
            try:
                from bpy_extras.object_utils import world_to_camera_view
                _r = sc.render.resolution_x; _h2 = sc.render.resolution_y
                _rows = globals().get("rows") or []
                _pc = globals().get("now_c") or {}
                pts = []
                for rr in _rows:
                    if em.classify(rr[5], gate, red) == "ok":
                        continue
                    mp = (Vector(_pc[rr[0]][rr[1]]) + Vector(_pc[rr[0]][rr[2]])) * 0.5
                    nd = world_to_camera_view(sc, cam, mp)
                    if 0.0 <= nd.x <= 1.0 and 0.0 <= nd.y <= 1.0 and nd.z > 0:
                        pts.append([round(nd.x, 3), round(1.0 - nd.y, 3)])
                HL_PX[name] = pts[::40] if len(pts) > 400 else pts
            except Exception as _e:
                print("HLPX fail %s" % _e, file=sys.stderr)
            sc.render.filepath = os.path.join(outdir, name)
            bpy.ops.render.render(write_still=True)
            print("SHOT", sc.render.filepath)


# ---- 1) 静息 ----
if baseline == "zero":                      # P0 口径：只清零旋转，location/scale 保留 glTF 的骨位偏移
    for _pb in arm.pose.bones:
        _pb.rotation_mode = "XYZ"
        _pb.rotation_euler = (0.0, 0.0, 0.0)
        _pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
    arm.update_tag()
    bpy.context.view_layer.update()
    print("BASELINE zero-pose", file=sys.stderr)
rest_c = snap(False)
lo, hi = bbox(rest_c)
if FLOOR:
    FLOOR.location.z = lo[2] - 0.003
zoom = (scale > 0 or dist > 0)
if zoom:
    t0 = frame_target(rest_c, (preview.split(":")[0] if preview else "skirt"))
    target = Vector((0.0, t0.y, t0.z))   # 特写对准身体轴线：取件质心会把画面顶偏
else:
    target = Vector(em.barycenter([p for cs in rest_c.values() for p in cs]))
# 特写时按「腰高」推距离：dist 由 --dist 直接给，--scale 视作相对全身的取景比例
DIST = dist or ((hi[2] - lo[2]) * 0.9 if zoom else auto_dist(target))
print("DIST %.2fm target=(%.2f,%.2f,%.2f)" % (DIST, target.x, target.y, target.z))
shoot("rest", target, DIST)

# ---- 2) 摆姿 ----
for mn in mutes:
    _p = arm.pose.bones.get(mn)
    if _p:
        pose_util.mute(_p)
    else:
        print("MUTE_MISS %s" % mn, file=sys.stderr)
parsed = []
for spec in poses:
    parts = spec.split(":")
    if len(parts) != 3:
        raise SystemExit("pose 格式 bone:axis:deg，收到 %r" % spec)
    bone, axis, deg = parts[0], parts[1], float(parts[2])
    pb = arm.pose.bones.get(bone)
    if not pb:
        raise SystemExit("骨不存在：%s" % bone)
    parsed.append((pb, axis, deg))
hold = [p[0] for p in parsed]
if mode == "world":                     # 先全静音再统一摆：逐骨「静音+摆」会让后摆的骨读到已改过的父世界矩阵
    if chain_mute:
        for pb, _a, _d in parsed:
            _stack = [pb]
            while _stack:
                _q = _stack.pop()
                for _c in _q.children:
                    pose_util.mute(_c)
                    _stack.append(_c)
    for pb, _a, _d in parsed:
        pose_util.mute(pb)
    for pb, axis, deg in parsed:
        pose_util.set_world(pb, axis, deg)
else:
    for pb, axis, deg in parsed:
        idx = {"x": 0, "y": 1, "z": 2}[axis.lower()]
        pb.rotation_mode = "XYZ"
        e = list(pb.rotation_euler)
        e[idx] = math.radians(deg)
        pb.rotation_euler = e
arm.update_tag()
bpy.context.view_layer.update()
now_c = snap(True)

# 摆姿自检：几何没动就别往下渲「对照」——两张一样的图比没有图更误导。
# 实测 2026-12-09：mode=local 对 metarig 控制骨架不生效（rest/now 像素一致、max 0.0），
# 只有 mode=world 才真形变；这里把这种「静默空摆」变成显式退出码 2。
_dmax_mm = SF.max_disp_mm(rest_c, now_c)      # 坐标是米，图上口径是 mm
if _dmax_mm < 0.1 and not flag("allow-static"):
    print("POSE_NO_EFFECT 摆姿没有让任何网格移动（max %.3fmm）：mode=%s，pose=%s。"
          "多半是局部欧拉被骨架约束覆盖——换 --mode world 或检查骨名；"
          "确实要拍静息对照就加 --allow-static。" % (_dmax_mm, mode, ";".join(poses),
                                                    ), file=sys.stderr)
    sys.exit(2)

rows = all_rows(rest_c, now_c)
S = em.summarize(rows, gate, red)
print("红线 %d 橙 %d max %.1fmm %s（pose_move %.1fmm，mode=%s）"
      % (S["red"], S["orange"], S["max_mm"], S["max_obj"], _dmax_mm, mode))
t_red = tubes(rows, now_c, (1, 0.05, 0.05), "HL_red", radius=tube_mm / 1000.0)
t_org = tubes(rows, now_c, (1, 0.62, 0.25), "HL_org", radius=tube_mm / 1000.0)
shoot("now", target)
for o in (t_red, t_org):
    if o:
        o.hide_render = True

report = {"blend": bpy.data.filepath, "tag": tag, "pose": poses, "gate_mm": gate,
          "hl_px": {k: v for k, v in HL_PX.items() if "_now_" in k},
          "now": S, "captions": {"now": em.caption(S, "现状")}}

# ---- 3) 预期（可选）：带状加环线代理 ----
if preview:
    p = preview.split(":")
    obj_name, axis, lo, hi = p[0], p[1], float(p[2]), float(p[3])
    cuts = int(p[4]) if len(p) > 4 else 1
    src = next((o for o in bpy.data.objects if o.name.startswith(obj_name)), None)
    if not src:
        print("PREVIEW_SKIP 无此件", obj_name)
    else:
        dup = src.copy()
        dup.data = src.data.copy()
        dup.name = src.name + "_PREVIEW"
        dup.animation_data_clear()
        bpy.context.collection.objects.link(dup)
        bpy.context.view_layer.objects.active = dup
        dup.select_set(True)
        src.select_set(False)
        idx = {"x": 0, "y": 1, "z": 2}[axis.lower()]
        bpy.ops.object.mode_set(mode="EDIT")
        bm = bmesh.from_edit_mesh(dup.data)
        for v in bm.verts:
            v.select = lo <= v.co[idx] <= hi
        nsel = sum(1 for v in bm.verts if v.select)
        bmesh.update_edit_mesh(dup.data)
        bpy.ops.mesh.subdivide(number_cuts=cuts)
        bpy.ops.object.mode_set(mode="OBJECT")
        if psmooth > 0:
            try:
                bpy.context.view_layer.objects.active = dup
                bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
                bpy.ops.object.vertex_group_smooth(group_select_mode="ALL",
                                                   factor=0.5, repeat=psmooth)
                bpy.ops.object.mode_set(mode="OBJECT")
                print("PREVIEW SMOOTH %d 轮" % psmooth)
            except Exception as _e:   # 平滑拿不到就明说，别让 expected 冒充改善
                bpy.ops.object.mode_set(mode="OBJECT") if bpy.context.object and                     bpy.context.object.mode != "OBJECT" else None
                print("PREVIEW SMOOTH_SKIP %s: %s" % (type(_e).__name__, _e))
        src.hide_set(True)
        src.hide_render = True
        print("PREVIEW", dup.name, "sel", nsel, "verts", len(dup.data.vertices))
        meshes = [o for o in bpy.data.objects
                  if o.type == "MESH" and not o.hide_render and len(o.data.vertices) > 0]
        rest2 = snap(False)
        exp_c = snap(True)
        rows2 = all_rows(rest2, exp_c)
        S2 = em.summarize(rows2, gate, red)
        print("PREVIEW 红线 %d 橙 %d max %.1fmm %s" % (S2["red"], S2["orange"], S2["max_mm"], S2["max_obj"]))
        # 加环只补新边、不改老边权重：若读数与现状逐项相同，这张「预期」没有任何证据价值，
        # 写出去反而会被当成「修完就好了」。实测 2026-12-09 甜品店服 .017：20/44/38.3 三项全等。
        _same = (S2["red"], S2["orange"], round(S2["max_mm"], 1)) == (
            S["red"], S["orange"], round(S["max_mm"], 1))
        if _same:
            print("PREVIEW_NO_EFFECT 加 %d 环后读数与现状相同（%d/%d/%.1fmm），不写预期态"
                  "——环线只补新边，老边拉伸没变；要真降必须同时平滑权重"
                  % (cuts, S2["red"], S2["orange"], S2["max_mm"]), file=sys.stderr)
            for _f in os.listdir(outdir):      # 清掉上次可能留下的 expected 图，免得 sheet 误用
                if _f.startswith(tag + "_expected_"):
                    os.remove(os.path.join(outdir, _f))
            report["preview_no_effect"] = True
        else:
            tubes(rows2, exp_c, (1, 0.05, 0.05), "HL_red_p", radius=tube_mm / 1000.0)
            tubes(rows2, exp_c, (1, 0.62, 0.25), "HL_org_p", radius=tube_mm / 1000.0)
            shoot("expected", target)
            report["expected"] = S2
            _cap = dict(S2)
            _cap["max_obj"] = str(_cap.get("max_obj") or "").replace("_PREVIEW", "")
            report["captions"]["expected"] = em.caption(_cap, "预期(%s+%d环)" % (obj_name, cuts))

with open(os.path.join(outdir, tag + "_metrics.json"), "w", encoding="utf-8") as f:
    json.dump(report, f, ensure_ascii=False, indent=2)
print("METRICS", os.path.join(outdir, tag + "_metrics.json"))
pose_util.unmute_all()
print("DONE")
