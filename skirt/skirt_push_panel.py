"""裙后片外扩（最小建模修补试验）：只推「后侧下摆」，不动其他区域。

w = smoothstep(y 阈值) * smoothstep(z 下摆) * 侧向锥，位移沿 XY 径向。
用法：blender -b -P _rigcheck/skirt_push_panel.py -- <glb> <zcap> <out.glb> [PUSH=10] [TAG=x] [Y0=0.02] [Z1=0.56]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, math, os, bmesh
from collections import Counter
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
glb, zcap, outg = argv[0], float(argv[1]), argv[2]
def arg(k, d):
    import os as _o, sys as _s
    from core.cli import opt
    return opt(argv, k, d, eq=True)
PUSH = arg("PUSH", 10.0) / 1000.0
TAG = arg("TAG", "x")
Y0 = arg("Y0", 0.02)
Z1 = arg("Z1", 0.56)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)
body = max([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: len(o.data.vertices))
me = body.data; mw = body.matrix_world
gn = {g.index: g.name for g in body.vertex_groups}
n = len(me.vertices)
co = [mw @ v.co for v in me.vertices]
cx = sum(c.x for c in co) / n; cy = sum(c.y for c in co) / n
top1 = [None] * n
for v in me.vertices:
    gs = list(v.groups)
    if gs: top1[v.index] = gn[max(gs, key=lambda g: g.weight).group]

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
cand = []
for vs in isl:
    if len(vs) < 200: continue
    zs = [co[i].z for i in vs]
    if min(zs) < 0.25 or max(zs) > zcap or (max(zs) - min(zs)) < 0.10: continue
    if max(math.hypot(co[i].x - cx, co[i].y - cy) for i in vs) < 0.115: continue
    bins = len({int((math.atan2(co[i].y - cy, co[i].x - cx) + math.pi) / (2 * math.pi) * 36) % 36 for i in vs})
    if bins < 18: continue
    if Counter((top1[i] or "-").split(".")[0] for i in vs).most_common(1)[0][0] not in ACC: continue
    cand.append((len(vs), vs))
cand.sort(key=lambda t: -t[0])
skirtV = set(cand[0][1])
z0 = min(co[i].z for i in skirtV); z1 = max(co[i].z for i in skirtV)
print("SKIRT %s n=%d z %.3f-%.3f" % (TAG, len(skirtV), z0, z1))

def ss(a, b, x):
    if a == b: return 1.0 if x >= b else 0.0
    t = max(0.0, min(1.0, (x - a) / (b - a)))
    return t * t * (3 - 2 * t)

moved = 0; dmax = 0.0
for i in skirtV:
    p = co[i]
    wy = ss(Y0, Y0 + 0.06, p.y - cy)          # 只动后侧
    wz = 1.0 - ss(Z1 - 0.06, Z1, p.z)          # 只动下摆（越低越满）
    w = wy * wz
    if w <= 1e-3: continue
    r = Vector((p.x - cx, p.y - cy, 0.0))
    if r.length < 1e-6: continue
    d = r.normalized() * (PUSH * w)
    body.data.vertices[i].co += mw.inverted().to_3x3() @ d
    moved += 1; dmax = max(dmax, d.length)
print("PUSH %s mm=%.1f moved=%d dmax=%.2fmm" % (TAG, PUSH * 1000, moved, dmax * 1000))

bpy.ops.export_scene.gltf(filepath=outg, export_format="GLB", use_selection=False,
                          export_apply=False, export_animations=True)
print("OUT", outg)
