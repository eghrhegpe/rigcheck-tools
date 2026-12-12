"""把自动裙骨的权重裁回裙片岛内，其它顶点清零并重新归一化。

背景：ColeHu/skirt_bone_generator 在「单 mesh 全身 + 只选一部分顶点」的资产上，
会把 AutoSkirt 权重写到整张网格（实测 30578 / 30904 顶点带权重，z 跨度 0.000–0.972）。
后果是转裙骨时上身/腿一起被拖，单链 30° 就 271 条红线。

用法：blender -b -P _rigcheck/skirt_weight_clip.py -- <in.glb> <out.glb> <zmin_cap> <zmax_cap> <rmin> [keep]
  keep=island（默认，按岛筛裙片）| sel（保留原有非零权重顶点）
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, math, bmesh, os
HMIN = float(os.environ.get("SKIRT_HMIN", "0.10"))

argv = sys.argv[sys.argv.index("--") + 1:]
src, dst = argv[0], argv[1]
zcap_lo, zcap_hi, rmin = float(argv[2]), float(argv[3]), float(argv[4])
zfloor = float(argv[5]) if len(argv) > 5 else 0.0
takeover = (len(argv) > 6 and argv[6] == "takeover")
ALLOW = ("AutoSkirt_", "DEF-spine", "DEF-pelvis")
PROTECT = ("DEF-thigh", "DEF-calf", "DEF-shin", "DEF-foot", "DEF-toe")

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=src)
body = max([o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 500], key=lambda o: len(o.data.vertices))
me = body.data
cx = sum((body.matrix_world @ v.co).x for v in me.vertices) / len(me.vertices)
cy = sum((body.matrix_world @ v.co).y for v in me.vertices) / len(me.vertices)

bm = bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
seen, comps = set(), []
for v in bm.verts:
    if v.index in seen:
        continue
    seen.add(v.index); stack = [v]; ids = [v.index]
    while stack:
        cur = stack.pop()
        for e in cur.link_edges:
            o = e.other_vert(cur)
            if o.index not in seen:
                seen.add(o.index); stack.append(o); ids.append(o.index)
    comps.append(ids)

keep = set()
ZONE = ("zone" in argv[5:])
if ZONE:
    for v in me.vertices:
        w = body.matrix_world @ v.co
        if zfloor <= w.z <= zcap_hi and math.hypot(w.x-cx, w.y-cy) >= rmin:
            keep.add(v.index)
for ids in comps:
    zs, rs = [], []
    for i in ids:
        w = body.matrix_world @ me.vertices[i].co
        zs.append(w.z); rs.append(math.hypot(w.x - cx, w.y - cy))
    if ZONE: continue
    if min(zs) <= zcap_lo and min(zs) >= zfloor and max(zs) <= zcap_hi and (max(zs) - min(zs)) >= HMIN and max(rs) >= rmin:
        keep.update(ids)

sk = [g for g in body.vertex_groups if g.name.startswith("AutoSkirt")]
cleared = 0
for v in me.vertices:
    if v.index in keep:
        continue
    touched = False
    for g in sk:
        try:
            g.remove([v.index]); touched = True
        except RuntimeError:
            pass
    if touched:
        cleared += 1
        keepw = sum(gg.weight for gg in v.groups
                    if body.vertex_groups[gg.group].name.startswith(PROTECT))
        tot = sum(gg.weight for gg in v.groups
                  if not body.vertex_groups[gg.group].name.startswith(PROTECT))
        free = max(0.0, 1.0 - keepw)
        if tot > 0:
            for gg in v.groups:
                if body.vertex_groups[gg.group].name.startswith(PROTECT):
                    continue
                gg.weight = gg.weight / tot * free

def thigh_sum():
    tot = 0.0
    for v in me.vertices:
        for g in v.groups:
            if body.vertex_groups[g.group].name.startswith(PROTECT):
                tot += g.weight
    return tot

if takeover:
    tsum_before = thigh_sum()
    fixed = 0
    for v in me.vertices:
        if v.index not in keep:
            continue
        gs = [(g.group, g.weight) for g in v.groups]
        names = {gi: body.vertex_groups[gi].name for gi, _w in gs}
        for gi, w in gs:
            n = names[gi]
            if n.startswith(ALLOW) or n.startswith(PROTECT):
                continue
            body.vertex_groups[gi].remove([v.index])
            fixed += 1
        # 白名单里的旧骨权重压到 <=0.25，裙骨优先
        for gi, w in gs:
            n = names[gi]
            if n.startswith("AutoSkirt_"):
                continue
            if body.vertex_groups[gi].name.startswith(ALLOW):
                try:
                    body.vertex_groups[gi].add([v.index], min(w, 0.25), "REPLACE")
                except RuntimeError:
                    pass
        keepw = sum(gg.weight for gg in v.groups
                    if body.vertex_groups[gg.group].name.startswith(PROTECT))
        tot = sum(gg.weight for gg in v.groups
                  if not body.vertex_groups[gg.group].name.startswith(PROTECT))
        free = max(0.0, 1.0 - keepw)
        if tot > 0:
            for gg in v.groups:
                if body.vertex_groups[gg.group].name.startswith(PROTECT):
                    continue
                gg.weight = gg.weight / tot * free
        fixed += 1
    print("TAKEOVER edges %d  thigh_sum %.1f -> %.1f" % (fixed, tsum_before, thigh_sum()))

print("KEEP %d  CLEARED %d  groups %d" % (len(keep), cleared, len(sk)))
bpy.ops.object.select_all(action="DESELECT")
body.select_set(True); bpy.context.view_layer.objects.active = body
bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", use_selection=False,
                          export_animations=False, export_skins=True, export_yup=True)
print("WROTE", dst)
