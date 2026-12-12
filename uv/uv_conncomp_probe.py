"""uv_conncomp_probe.py — 按 3D 连通壳逐块 unwrap 的可行性探针（2026-12-02）.

用途：回答「能不能按连通域生成 UV / 一个壳能不能只出一个岛」。
做法：导入白模（建议先用 0.1mm 焊过的 OBJ）→ 按边邻接拆 3D 连通壳 → 每壳单独
`uv.unwrap` 到新 UV 层 → 数每壳 UV 岛、边界边、非流形边，输出 JSON/OBJ。

注意：
- 这是试验探针，不是交付工具；结果不保证单壳单岛（开壳/非流形壳会被展成多岛）。
- **已绑权重的资产禁止为了本探针焊接/改拓扑**；本探针本身不焊接，只读导入。
- UV 岛口径与 `uv_peek` 一致：角键 = (vertex_index, round(u,4), round(v,4))。

用法：
  blender -b --python _rigcheck/uv_conncomp_probe.py -- --src x_welded.obj \
      --out-json r.json [--out-obj y.obj] [--margin 0.002]
"""

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys
from core import cli
import bpy
import bmesh
import json
import os
import sys
from pathlib import Path

UV_CONNCOMP_REV = 1
argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


arg = cli.opt_in(argv)


src = arg("--src")
out_json = arg("--out-json")
out_obj = arg("--out-obj")
margin = float(arg("--margin", "0.002"))
if not src or not out_json:
    raise SystemExit("need --src and --out-json")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mesh_topo import lazy_union_find  # noqa: E402  UV 岛并查集
import riglib  # noqa: E402

meshes, _, _ = riglib.import_model(src)
meshes = [o for o in meshes if o.type == "MESH"]
if not meshes:
    raise SystemExit("no mesh")
if len(meshes) > 1:
    bpy.ops.object.select_all(action="DESELECT")
    for o in meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.join()
ob = bpy.context.view_layer.objects.active
me = ob.data

# 新 UV 层（保留原 UV 作对照）
uv = me.uv_layers.new(name="conncomp_probe")
me.uv_layers.active = uv

# ---- 3D 连通壳（按边邻接） ----
bm = bmesh.new()
bm.from_mesh(me)
bm.verts.ensure_lookup_table()
visited = set()
comps = []
for v in bm.verts:
    if v.index in visited:
        continue
    stack = [v]
    visited.add(v.index)
    comp = []
    while stack:
        vv = stack.pop()
        comp.append(vv.index)
        for e in vv.link_edges:
            ov = e.other_vert(vv)
            if ov.index not in visited:
                visited.add(ov.index)
                stack.append(ov)
    comps.append(sorted(comp))

vert_comp = {}
for ci, comp in enumerate(comps):
    for vi in comp:
        vert_comp[vi] = ci
comp_faces = {ci: [] for ci in range(len(comps))}
for p in me.polygons:
    comp_faces[vert_comp[p.vertices[0]]].append(p.index)

comp_edges = {ci: {"boundary": 0, "nonmanifold": 0} for ci in range(len(comps))}
for e in bm.edges:
    ci = vert_comp[e.verts[0].index]
    if e.is_boundary:
        comp_edges[ci]["boundary"] += 1
    if not e.is_manifold:
        comp_edges[ci]["nonmanifold"] += 1
bm.free()


def uv_islands_in_faces(face_ids):
    """在 active UV 层上数选定面的 UV 岛（角键 = 顶点索引 + round(uv,4)）。"""
    layer = me.uv_layers.active
    if layer is None:
        return None
    uvdata = layer.data
    find, union, count = lazy_union_find()

    loops = []
    for pi in face_ids:
        p = me.polygons[pi]
        ls = [p.loop_start + j for j in range(p.loop_total)]
        if not ls or max(ls) >= len(uvdata):
            continue
        loops.extend(ls)
        for i in range(len(ls)):
            union(ls[i], ls[(i + 1) % len(ls)])
    keymap = {}
    for li in loops:
        vi = me.loops[li].vertex_index
        u, v = uvdata[li].uv
        k = (vi, round(u, 4), round(v, 4))
        if k in keymap:
            union(keymap[k], li)
        else:
            keymap[k] = li
    return count() if loops else 0


results = []
for ci, comp in enumerate(comps):
    faces = comp_faces[ci]
    if not faces:
        continue
    bpy.ops.object.mode_set(mode="OBJECT")
    for p in me.polygons:
        p.select = False
    for e in me.edges:
        e.select = False
    for v in me.vertices:
        v.select = False
    for vi in comp:
        me.vertices[vi].select = True
    for pi in faces:
        me.polygons[pi].select = True
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    err = None
    try:
        bpy.ops.uv.unwrap(method="ANGLE_BASED", margin=margin)
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
    try:
        bpy.ops.object.mode_set(mode="OBJECT")
    except Exception:
        pass
    n_isl = uv_islands_in_faces(faces) if err is None else None
    results.append({
        "component": ci,
        "verts": len(comp),
        "faces": len(faces),
        "boundary_edges": comp_edges[ci]["boundary"],
        "nonmanifold_edges": comp_edges[ci]["nonmanifold"],
        "unwrap_error": err,
        "uv_islands": n_isl,
    })

ok = [r for r in results if r["uv_islands"] is not None]
summary = {
    "tool": "uv_conncomp_probe",
    "rev": UV_CONNCOMP_REV,
    "src": src,
    "components": len(comps),
    "components_with_faces": len(results),
    "unwrap_failed": sum(1 for r in results if r["unwrap_error"]),
    "total_uv_islands_after": sum(r["uv_islands"] or 0 for r in results),
    "single_island_components": sum(1 for r in ok if r["uv_islands"] == 1),
    "multi_island_components": sum(1 for r in ok if r["uv_islands"] and r["uv_islands"] > 1),
    "open_components": sum(1 for r in results if r["boundary_edges"] > 0),
    "nonmanifold_components": sum(1 for r in results if r["nonmanifold_edges"] > 0),
    # R38-F17：明细列表必须另起键名 —— 原名也叫 "components"，与上面的总数同名，
    # dict 字面量后写的覆盖先写的：JSON 里 components 变成 list，总组件数被静默吞掉，
    # 机读方 int()/排序直接崩。总数保留 "components"，明细改 "component_details"。
    "component_details": results,
}
Path(out_json).write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
print("CONNCOMP", json.dumps({k: v for k, v in summary.items() if k != "component_details"}, ensure_ascii=False))

if out_obj:
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.pack_islands(rotate=True, margin=margin)
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.wm.obj_export(filepath=os.path.abspath(out_obj), export_uv=True,
                          export_normals=True, export_materials=False)
    print("saved", out_obj)
