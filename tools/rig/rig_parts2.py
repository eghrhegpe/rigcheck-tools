"""部位插件化绑骨驱动：parts/ 下每个模块自带骨声明 / 认领 / 权重 / 允许骨集，
本脚本只负责建 ctx、按 ORDER 跑认领、建骨、写权重、出 selftest 表 + leak 审计。
入口定位：专用部位绑骨链（非通用建骨 builder；通用建骨见 run.py skelbuild / tools/rig/STANDARD.md）。

用法: blender -b -P _rigcheck/rig_parts2.py -- <v8.obj> <out.glb> [--render outdir]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, math, bmesh
from collections import Counter
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from core.eval import evald as _evald  # noqa: E402  （唯一实现：core/eval.py）
import parts
from parts.reframe import fit
from parts.base import Part

a = sys.argv[sys.argv.index("--") + 1:]
if "--list" in a:
    for P in parts.PARTS:
        print("PART %-10s bones=%d" % (P().name, len(P().bones({}))))
    sys.exit(0)
src, outg = a[0], a[1]
RENDER = a[a.index("--render") + 1] if "--render" in a else None
ONLY = a[a.index("--part") + 1] if "--part" in a else None
# 髋先验：骨架生成器的「腿长」入口。默认 0.47 是件形先验，比例被调整过时必须显式传入
HIP_PRIOR = float(a[a.index("--hip-prior") + 1]) if "--hip-prior" in a else 0.47
if ONLY:
    parts.PARTS = [P for P in parts.PARTS if P().name in (ONLY, "core") or P().name.startswith(ONLY)]
    print("ONLY", [P().name for P in parts.PARTS])

bpy.ops.wm.read_factory_settings(use_empty=True)
if src.lower().endswith(".obj"): bpy.ops.wm.obj_import(filepath=src)
else: bpy.ops.import_scene.gltf(filepath=src)
o = max([x for x in bpy.data.objects if x.type == "MESH"], key=lambda x: len(x.data.vertices))
for ob in bpy.context.selected_objects: ob.select_set(False)
o.select_set(True); bpy.context.view_layer.objects.active = o
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
me = o.data; MW = o.matrix_world
bm = bmesh.new(); bm.from_mesh(me)
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
# ---- 部位预处理（加环/切缝），在认领前跑 ----
for P in parts.PARTS:
    if P().prep(bm, {"n": len(bm.verts)}):
        print("PREP %-10s verts=%d" % (P().name, len(bm.verts)))
        bm.verts.ensure_lookup_table()
bm.to_mesh(me); bm.free(); me.update()
co = [MW @ v.co for v in me.vertices]; n = len(co)
cx = sum(c.x for c in co)/n; cy = sum(c.y for c in co)/n
H = max(c.z for c in co) - min(c.z for c in co)

bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen = set(); isl = []
for f in bm.faces:
    if f.index in seen: continue
    st = [f]; seen.add(f.index); vs = set()
    while st:
        c = st.pop()
        for v in c.verts: vs.add(v.index)
        for e in c.edges:
            for nf in e.link_faces:
                if nf.index not in seen: seen.add(nf.index); st.append(nf)
    isl.append(sorted(vs))
bm.free()
INFO = []
for vs in isl:
    zs = [co[i].z for i in vs]; ys = [co[i].y for i in vs]
    INFO.append(dict(vs=vs, n=len(vs), z0=min(zs), z1=max(zs),
                     rm=max(math.hypot(co[i].x-cx, co[i].y-cy) for i in vs),
                     ay=sum(abs(y) for y in ys)/len(ys)))
def ramp(v, lo, hi): return max(0.0, min(1.0, (v-lo)/(hi-lo))) if hi != lo else 1.0
ctx = dict(co=co, n=n, cx=cx, cy=cy, H=H, isl=INFO, ramp=ramp)
ctx["ref"] = fit(co, n, hip_prior=HIP_PRIOR)
print("HIPPRIOR %.3f -> z_hip=%.4f" % (HIP_PRIOR, ctx["ref"].z_hip))
ctx["isl_of"] = {v: k for k, it in enumerate(INFO) for v in it["vs"]}
ADJ = {}
for e in me.edges:
    a_, b_ = e.vertices
    ADJ.setdefault(a_, []).append(b_)
    ADJ.setdefault(b_, []).append(a_)
ctx["adj"] = ADJ
print("ADJ edges=%d" % len(me.edges))
print("MESH n=%d islands=%d H=%.3f" % (n, len(isl), H))

# ---- 认领 ----
taken = set(); part = {}; owner = {}; inst = {}
for P in parts.PARTS:
    p_ = P(); inst[P] = p_
    got = p_.claim(ctx, taken)
    k = 0
    for i, sub in got.items():
        if i in taken: continue
        part[i] = sub; owner[i] = p_; taken.add(i); k += 1
    print("CLAIM %-10s %5d" % (p_.name, k))

# ---- 建骨 ----
ad = bpy.data.armatures.new("PARTS"); ao = bpy.data.objects.new("PARTS", ad)
bpy.context.scene.collection.objects.link(ao); bpy.context.view_layer.objects.active = ao
bpy.ops.object.mode_set(mode="EDIT")
eb = ad.edit_bones
made = {}
for P in parts.PARTS:
    for nm, h, t, par in P().bones(ctx):
        b = eb.new(nm); b.head = Vector(h); b.tail = Vector(t)
        b.parent = made.get(par) if par else None
        made[nm] = b
bpy.ops.object.mode_set(mode="OBJECT")
print("BONES", len(ad.bones))

o.parent = ao
mod = o.modifiers.new("Armature", "ARMATURE"); mod.object = ao
G = {b.name: o.vertex_groups.new(name=b.name) for b in ad.bones}
def W(nm, i, val):
    if val > 1e-4: G[nm].add([i], min(1.0, val), "REPLACE")

# ---- 权重 ----
for i, sub in part.items():
    owner[i].weight(ctx, i, sub, W)

# ---- selftest + leak ----
gname = {g.index: g.name for g in o.vertex_groups}
allowed_all = {}
for P in parts.PARTS:
    for nm in P().allowed(ctx): allowed_all.setdefault(P().name, set()).add(nm)
own = {}
for P in parts.PARTS:
    own.setdefault(P().name, set()).update(nm for nm, _, _, _ in P().bones(ctx))
leak = {}; cov = {}
for i, sub in part.items():
    base = owner[i].name
    ok = allowed_all[base] | own[base]
    for ge in me.vertices[i].groups:
        if ge.weight <= 1e-4: continue
        nm = gname[ge.group]
        cov[base] = cov.get(base, 0) + 1
        if nm not in ok: leak[(base, nm)] = leak.get((base, nm), 0) + 1
print("SELFTEST")
for P in parts.PARTS:
    nm = P().name
    c = sum(1 for i in part if owner[i].name == nm)
    print("  %-10s claimed=%5d bones=%2d allowed=%2d leak=%d" %
          (nm, c, len(own.get(nm, ())), len(allowed_all.get(nm, ())),
           sum(v for (b, _), v in leak.items() if b == nm)))
print("LEAK_TOTAL", sum(leak.values()))
for k, v in list(leak.items())[:6]: print("  LEAK", k, v)

if RENDER:
    import mathutils, os as _os
    sc = bpy.context.scene
    cd = bpy.data.cameras.new("C"); cam = bpy.data.objects.new("C", cd); sc.collection.objects.link(cam)
    _crop = _os.environ.get("CROP", "")
    if _crop == "arm":
        cd.type = "ORTHO"; cd.ortho_scale = 0.62; sc.camera = cam
        cam.location = mathutils.Vector((2.4, 0.21, 0.84)); cam.rotation_euler = (math.radians(90), 0, math.radians(90))
        RES = (700, 700)
    elif _crop == "shoulder":
        cd.type = "ORTHO"; cd.ortho_scale = 0.30; sc.camera = cam
        cam.location = mathutils.Vector((2.4, 0.135, 0.775)); cam.rotation_euler = (math.radians(90), 0, math.radians(90))
        RES = (700, 700)
    else:
        cd.type = "ORTHO"; cd.ortho_scale = 1.05; sc.camera = cam
        cam.location = mathutils.Vector((2.4, 0, 0.52)); cam.rotation_euler = (math.radians(90), 0, math.radians(90))
        RES = (640, 900)
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading; sh.light = "STUDIO"; sh.color_type = "SINGLE"
    sh.single_color = (0.72, 0.74, 0.78); sh.show_shadows = False
    sh.show_cavity = True; sh.cavity_type = "BOTH"
    sc.render.resolution_x, sc.render.resolution_y = RES
    sc.world = bpy.data.worlds.new("W"); sc.world.color = (0.95, 0.95, 0.97)
    def rot(nm, deg, axis):
        pb = ao.pose.bones.get(nm)
        if not pb: return
        Mw = ao.matrix_world @ pb.matrix; hw = Mw.to_translation()
        R4 = mathutils.Matrix.Rotation(math.radians(deg), 4, mathutils.Vector(axis))
        pb.matrix = ao.matrix_world.inverted() @ (mathutils.Matrix.Translation(hw) @ R4 @ mathutils.Matrix.Translation(-hw) @ Mw)
    EDG = [(e.vertices[0], e.vertices[1]) for e in me.edges]
    def evl():
        return _evald(o)   # 唯一实现：core/eval.py
    for pb in ao.pose.bones: pb.matrix_basis = mathutils.Matrix.Identity(4)
    bpy.context.view_layer.update(); V0 = evl()
    L0 = [(V0[i]-V0[j]).length for i, j in EDG]
    PL = []
    for it in _os.environ.get("POSES", "T,A45,ELB90").split(","):
        it = it.strip()
        if it == "T": PL.append(("T", lambda: None)); continue
        if it == "ELB90": PL.append((it, lambda: (rot("DEF-forearm.L", -90, (1,0,0)), rot("DEF-forearm.R", 90, (1,0,0))))); continue
        pre = "".join(c for c in it if c.isalpha()); deg = float("".join(c for c in it if c.isdigit() or c == "."))
        ax = (0, 0, 1) if pre == "FWD" else (1, 0, 0)
        sg = 1 if pre == "UP" else -1
        shw = float(_os.environ.get("SHW", "0"))
        def mk(d, a, s):
            def f():
                if shw:
                    rot("DEF-shoulder.L", s*d*shw, a); rot("DEF-shoulder.R", -s*d*shw, a)
                    bpy.context.view_layer.update()
                rot("DEF-upper_arm.L", s*d, a); rot("DEF-upper_arm.R", -s*d, a)
            return f
        PL.append((it if not shw else it + "_sh%d" % int(shw*100), mk(deg, ax, sg)))
    for tag, fn in PL:
        for pb in ao.pose.bones: pb.matrix_basis = mathutils.Matrix.Identity(4)
        bpy.context.view_layer.update()
        fn(); bpy.context.view_layer.update()
        sc.render.filepath = "%s/%s.png" % (RENDER, tag)
        bpy.ops.render.render(write_still=True); print("R", tag)
        V = evl()
        arm = sorted(abs((V[i]-V[j]).length/L0[t]-1) for t,(i,j) in enumerate(EDG)
                     if L0[t] > 1e-6 and abs(co[i].y) > 0.18)
        rs = sorted(abs((V[i]-V[j]).length/L0[t]-1) for t,(i,j) in enumerate(EDG) if L0[t] > 1e-6)
        band = [i for i in range(len(V0)) if 0.08 < abs(co[i].y) < 0.24 and 0.68 < co[i].z < 0.86]
        dy = sorted(abs(V[i].y - V0[i].y) for i in band)
        dz = sorted(abs(V[i].z - V0[i].z) for i in band)
        tx = [abs(V[i].y) for i in range(len(V0)) if abs(co[i].y) < 0.10 and 0.70 < co[i].z < 0.84]
        print("SHOULDER %-6s n=%d dyMax=%.0fmm dyP50=%.1fmm dzMax=%.0fmm | 躯干肩带宽 %.0fmm → %.0fmm" % (
            tag, len(band), dy[-1]*1000, dy[len(dy)//2]*1000, dz[-1]*1000,
            max(tx)*2*1000, max([abs(V[i].y) for i in range(len(V0)) if abs(co[i].y) < 0.10 and 0.70 < co[i].z < 0.84])*2*1000))
        TOR = {"DEF-chest", "DEF-spine", "DEF-neck", "DEF-pelvis"}
        ARM = {"DEF-shoulder.L", "DEF-shoulder.R", "DEF-upper_arm.L", "DEF-upper_arm.R"}
        gi = {g.index: g.name for g in o.vertex_groups}
        dom = []
        for v in me.vertices:
            best, bw = None, -1
            for g in v.groups:
                if g.weight > bw: bw, best = g.weight, gi.get(g.group)
            dom.append(best)
        gtxt = []
        for sgn in (1, -1):
            tor = [abs(V[i].y) for i in range(len(V)) if dom[i] in TOR and sgn*V0[i].y > 0.04 and 0.72 < V0[i].z < 0.86]
            arm_s = [abs(V[i].y) for i in range(len(V)) if dom[i] in ARM and sgn*V0[i].y > 0.04 and 0.72 < V0[i].z < 0.86]
            if tor and arm_s:
                gtxt.append("%s 躯干外缘%.0f/袖内缘%.0f/躯干上沿z%.0f" % ("L" if sgn>0 else "R", max(tor)*1000, min(arm_s)*1000,
                max([V[i].z for i in range(len(V)) if dom[i] in TOR and sgn*V[i].y > 0.04 and 0.72 < V0[i].z < 0.86])*1000))
        th = []
        for sfx in ("L", "R"):
            pb = ao.pose.bones.get("DEF-upper_arm." + sfx)
            if not pb: continue
            Mw = ao.matrix_world @ pb.matrix; hd = Mw.to_translation()
            axd = ((ao.matrix_world @ pb.tail) - hd).normalized()
            rs = []
            for i in range(len(V)):
                if dom[i] not in ("DEF-shoulder." + sfx, "DEF-upper_arm." + sfx, "DEF-forearm." + sfx): continue
                w = V[i] - hd; t = w.dot(axd)
                if 0.030 < t < 0.065: rs.append((w - axd * t).length)
            if rs: th.append("%s r%.1f/%.1fmm" % (sfx, sum(rs)/len(rs)*1000, max(rs)*1000))
        # 位移按 rest |y| 分桶 + 支点投影
        buckets = [(0.08,0.12),(0.12,0.16),(0.16,0.20),(0.20,0.24),(0.24,0.28),(0.28,0.34)]
        seg = []
        for lo, hi in buckets:
            ids = [i for i in range(len(V0)) if lo < abs(co[i].y) < hi and 0.68 < co[i].z < 0.86]
            if ids:
                seg.append("%.2f-%.2f:%.0fmm" % (lo, hi, sum((V[i]-V0[i]).length for i in ids)/len(ids)*1000))
        print("DISP %-6s %s" % (tag, " ".join(seg)))
        try:
            from bpy_extras.object_utils import world_to_camera_view as _w2c
            for bn, lbl in (("DEF-upper_arm.L", "SH"), ("DEF-forearm.L", "ELB")):
                pb = ao.pose.bones.get(bn); Mw = ao.matrix_world @ pb.matrix
                n = _w2c(sc, cam, Mw.to_translation())
                print("PIVOT %-6s %s %.4f %.4f" % (tag, lbl, n.x, n.y))
        except Exception as e: print("PIVOTERR", e)
        print("THICK %-6s 臂根半径(均/最外) %s" % (tag, " | ".join(th)))
        print("SEAM %-6s %s" % (tag, " | ".join(gtxt)))
        print("STRETCH %-6s max=%.2f p99=%.3f | arm n=%d max=%.2f p99=%.3f" % (
            tag, rs[-1], rs[int(len(rs)*0.99)], len(arm), arm[-1], arm[int(len(arm)*0.99)]))

if outg.endswith(".blend"):
    bpy.ops.wm.save_as_mainfile(filepath=outg)
else:
    bpy.ops.export_scene.gltf(filepath=outg, export_format="GLB", use_selection=False, export_animations=False)
print("OUT", outg)
