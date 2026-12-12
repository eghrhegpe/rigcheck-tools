"""skirt_cloth_ref.py — 裙摆参考轨：同一抬腿动作下，布料真解算当"真实"基线

    blender -b --factory-startup -P skirt_cloth_ref.py -- <blend> <outdir> [FRAMES=72] [TAG=cloth]

为什么要有这条
  · spring 只让裙"跟随 + 滞后"，**不会折叠、不会搭在腿上**；要判断 spring 参数够不够，
    得有一条"物理上真的会怎样"的轨做标尺。
  · Cloth 是衣物级真解算（腰口 pin、腿/躯干碰撞、重力），腿抬起来时裙会**被腿顶开、搭在腿面**；
    这就是引擎侧理想形状。Cloth 本身不进交付（顶点缓存引擎吃不了），只当参考。

口径
  · 裙件 `tripo_part_7` 关掉 Armature 修改器（不让裙骨抢），只留 Cloth；
  · 腰口 pin：z ≥ 0.515 权重 1，到 0.495 衰减到 0，往下自由；
  · 腿件 `tripo_part_1/_2` + 躯干 `tripo_part_4` 加 Collision；
  · 同一段动作（帧 1–12 静止 settle、34 抬到 70°、52 放下），和 `skirt_spring_probe.py` 完全同轨。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, math
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:]
src, outd = argv[0], argv[1]


def arg(name, default):
    import os as _o, sys as _s
    from core.cli import opt
    return opt(argv, name, default, eq=True)


FRAMES = arg("FRAMES", 72)
TAG = arg("TAG", "cloth")
os.makedirs(outd, exist_ok=True)

bpy.ops.wm.open_mainfile(filepath=src)
sc = bpy.context.scene
sc.render.fps = 24
arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
if arm.animation_data:
    arm.animation_data.action = None
    for tr in list(arm.animation_data.nla_tracks):
        arm.animation_data.nla_tracks.remove(tr)
for pb in arm.pose.bones:
    pb.matrix_basis.identity()

# 裙的**外皮**长在上衣件下摆（tripo_part_4，z ≤ 0.545）；tripo_part_7 只是内衬荷叶边。
# 参考轨要量眼睛看到的那一层，所以默认取 part_4 的裙带（PART=tripo_part_4 ZCUT=0.545）。
PARTN = os.environ.get("PART", "tripo_part_4")
ZCUT = float(os.environ.get("ZCUT", "0.545"))
real = bpy.data.objects[PARTN]

# ── 布料件必须"连续皮"：Tripo 出件在 UV 缝处把顶点拆开，直接解算会散成一条条带子
#    整片自由落体（实测 zmin 0.407 → −6.77 m）。所以复制一份、按 0.2mm 焊点，
#    这份**只用于参考轨**，不进交付、不动原件。
import bmesh
sim = real.copy()
sim.data = real.data.copy()
sim.name = "skirt_cloth_sim"
if PARTN != "tripo_part_7":
    # 只留裙带：上衣件上面那截躯干留在布料里会被重力拉成布口袋
    _bm = bmesh.new(); _bm.from_mesh(sim.data); _bm.verts.ensure_lookup_table()
    _kill = [v for v in _bm.verts if (sim.matrix_world @ v.co).z > ZCUT]
    bmesh.ops.delete(_bm, geom=_kill, context="VERTS")
    _bm.to_mesh(sim.data); _bm.free()
    print("CLOTH_REF 取裙带 z<=%.3f -> %d verts" % (ZCUT, len(sim.data.vertices)))
bpy.context.scene.collection.objects.link(sim)
for m in list(sim.modifiers):
    sim.modifiers.remove(m)
bm = bmesh.new()
bm.from_mesh(sim.data)
n0 = len(bm.verts)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0002)
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)   # 双层壳焊完法线可能朝里，布料会往里缩
bm.to_mesh(sim.data)
bm.free()
print("CLOTH_REF weld %d -> %d verts" % (n0, len(sim.data.vertices)))
real.hide_render = True

# ── 腰口 pin：整圈 z ≥ 0.515 权重 1；另外每个连通块各自的最上沿也 pin 住
#    （两层裙 + 缝断开后会有多个岛，没 pin 到的岛会整片掉下去）──
me = sim.data
par = list(range(len(me.vertices)))
def find(x):
    while par[x] != x:
        par[x] = par[par[x]]
        x = par[x]
    return x
for e in me.edges:
    a, b = find(e.vertices[0]), find(e.vertices[1])
    if a != b:
        par[a] = b
comps = {}
for v in me.vertices:
    comps.setdefault(find(v.index), []).append(v.index)
vg = sim.vertex_groups.new(name="PIN_WAIST")
pins = set()
PIN_TOP = float(os.environ.get("PIN_TOP", "0.515"))
PIN_FADE = float(os.environ.get("PIN_FADE", "0.020"))
RAMP = {}
for v in me.vertices:
    z = (sim.matrix_world @ v.co).z
    if z >= PIN_TOP:
        pins.add(v.index)
    elif z >= PIN_TOP - PIN_FADE:
        RAMP[v.index] = (z - (PIN_TOP - PIN_FADE)) / PIN_FADE
added = 0
for _r, idxs in comps.items():
    if any(i in pins for i in idxs):
        continue
    zmax = max((sim.matrix_world @ me.vertices[i].co).z for i in idxs)
    for i in idxs:
        if (sim.matrix_world @ me.vertices[i].co).z >= zmax - 0.006:
            pins.add(i)
    added += 1
vg.add(sorted(pins), 1.0, "REPLACE")
for _i, _w in RAMP.items():
    vg.add([_i], float(_w), "REPLACE")
print("CLOTH_REF comps=%d 补根岛=%d pin=%d/%d" % (len(comps), added, len(pins), len(me.vertices)))

SUBD = int(os.environ.get("SUBD", "1"))
if SUBD:
    sub = sim.modifiers.new("Subd", "SUBSURF")
    sub.subdivision_type = "SIMPLE"
    sub.levels = sub.render_levels = SUBD
    sub.quality = 1
    # 细分后顶点组/权重自动插值；Cloth 必须排在细分之后
    sim.modifiers.remove(sub) if False else None
cl = sim.modifiers.new("Cloth", "CLOTH")
skirt = sim   # 之后所有"裙"都指向布料件

st = cl.settings
st.quality = 8
st.mass = 0.25
st.air_damping = 1.0
st.tension_stiffness = float(os.environ.get("TENS","15"))
st.compression_stiffness = st.tension_stiffness
st.shear_stiffness = 5.0
st.bending_stiffness = float(os.environ.get("BEND","0.25"))
st.tension_damping = 5.0
st.compression_damping = 5.0
st.bending_damping = 0.5
st.vertex_group_mass = "PIN_WAIST"
st.pin_stiffness = 1.0
cs = cl.collision_settings
cs.use_collision = True
cs.distance_min = 0.004
cs.use_self_collision = False
cs.collision_quality = 3

for o in bpy.data.objects:
    if o.type != "MESH" or o.name in (skirt.name, real.name):
        continue
    if not o.name.startswith(("tripo_part_1", "tripo_part_2", "tripo_part_4")):
        continue
    # 碰撞体的法线方向决定布往哪边被推：朝里会把裙**吸**到腿上（实测裙带缩成箍）
    if os.environ.get("FIXCOLL", "1") == "1":
        _b = bmesh.new(); _b.from_mesh(o.data)
        bmesh.ops.recalc_face_normals(_b, faces=_b.faces)
        _b.to_mesh(o.data); _b.free()
    m = o.modifiers.new("Collision", "COLLISION")
    m.settings.damping = 0.5
    m.settings.thickness_outer = 0.002

# ── 同一段动作：抬腿 70° ──
th = arm.pose.bones["L_Thigh"]
th.rotation_mode = "XYZ"
for f, deg in ((1, 0), (12, 0), (34, 70), (52, 70), (FRAMES, 0)):
    th.rotation_euler[0] = math.radians(deg)
    th.keyframe_insert("rotation_euler", index=0, frame=f)
sc.frame_start, sc.frame_end = 1, FRAMES

# ── 渲染设置（与 skirt_spring_probe 同机位，便于三轨拼图）──
sc.render.engine = "BLENDER_WORKBENCH"
sh = sc.display.shading
sh.light = "STUDIO"
sh.color_type = "OBJECT"
sh.show_shadows = False
sh.show_cavity = True
sc.render.resolution_x, sc.render.resolution_y = 720, 900
skirt.color = (0.92, 0.42, 0.46, 1)
for nm, col in (("tripo_part_1", (0.62, 0.66, 0.72)), ("tripo_part_2", (0.62, 0.66, 0.72)),
                ("tripo_part_4", (0.70, 0.78, 0.90)), ("tripo_part_3", (0.84, 0.82, 0.80))):
    if nm in bpy.data.objects:
        bpy.data.objects[nm].color = (*col, 1)
for o in bpy.data.objects:
    if o.type == "MESH":
        o.hide_render = o.name not in (skirt.name, "tripo_part_1", "tripo_part_2",
                                       "tripo_part_3")   # 原件（real）必须挡住，别和 sim 叠着看
cam_d = bpy.data.cameras.new("c")
cam_d.type = "ORTHO"
cam_d.ortho_scale = 0.78
cam = bpy.data.objects.new("c", cam_d)
sc.collection.objects.link(cam)
sc.camera = cam
VIEWS = {"front": ((0, -2, 0.62), (math.pi / 2, 0, 0)),
         "side": ((2, 0, 0.62), (math.pi / 2, 0, math.pi / 2))}
SHOT_F = (1, 42, 56)

V = []
for f in range(1, FRAMES + 1):
    sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    ev = skirt.evaluated_get(dg)
    me = ev.to_mesh()
    mw = ev.matrix_world
    V.append([tuple(mw @ v.co) for v in me.vertices])
    ev.to_mesh_clear()
    if f in SHOT_F:
        print("CLOTH_VIS " + " ".join("%s=%s" % (o.name, o.hide_render) for o in bpy.data.objects if o.type == "MESH" and not o.hide_render))
        for vn, (loc, rot) in VIEWS.items():
            cam.location = loc
            cam.rotation_euler = rot
            sc.render.filepath = os.path.join(outd, "%s_f%02d_%s.png" % (TAG, f, vn))
            bpy.ops.render.render(write_still=True)
    if f % 12 == 0:
        print("CLOTH_REF f=%d zmin=%.3f" % (f, min(p[2] for p in V[-1])))

A = np.array(V)
np.savez_compressed(os.path.join(outd, "skirt_%s.npz" % TAG), V=A, keys=np.array(SHOT_F))
d = np.linalg.norm(A - A[0][None], axis=2) * 1000.0
print("CLOTH_READ disp_max_mm=%.2f vpeak_f=%d zmin=%.3f (rest zmin=%.3f)"
      % (float(d.max()), int(d.max(axis=1).argmax()) + 1, float(A[:, :, 2].min()), float(A[0, :, 2].min())))
print("CLOTH_DONE")
