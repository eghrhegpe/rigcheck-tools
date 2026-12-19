"""tripo_stageb.py — Tripo 重做线 stageB 通用管线（2026-11-29 收拢, docs/121 §教训的集齐版）

把散在 莲/.work/bind_tripo/stageB_rigify.py、碧蓝 route_c/stageB_uni.py、战舰少女 stageB_su3.py
三份 copy 的全部实测修复集齐成一个参数化工具：

  blender -b --factory-startup -P _rigcheck/tripo_stageb.py -- \
      --blend <stageA.blend> --glb <out.glb> --save <stageB.blend> \
      [--rig-name X_Rig] [--mesh-name Body]

内置修复（每条都有 docs 出处）：
  1. 删 face 子树（表情走贴图/morph, docs/201 noface -49%）
  2. 退化几何清理: 零面积面/松散点/0.1mm 焊接（AGENTS 先焊再谈别的）
  3. 删非流形面（碧蓝 118: 不删则 heat 全灭——228 NM 边案例）
  4. 拆岛(LOOSE)后逐岛 heat 再 join（战舰少女 121: 332 碎岛合体 heat 全局奇异,
     单岛全过; ⚠️ separate 保留的原对象=最大岛, 必须含在 heat 与 join 里）
  5. join 后单网格校验 + 零权重最近骨吸附兜底 + ≤4 影响
  6. deform-only GLB 导出（export_def_bones）
顺序纪律: 先拆岛后 generate（rigify 会生成 ~140 个 WGT-* 手感网格, 121 教训 4）。
"""
import bpy, sys, bmesh
from mathutils import Vector

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402  （主网格挑选唯一实现，曾 6 处逐字重复）

ARGS = _argv()
def kv(k, default=None):
    return ARGS[ARGS.index(k)+1] if k in ARGS else default
BLEND_IN = kv("--blend"); GLB_OUT = kv("--glb"); BLEND_OUT = kv("--save")
RIG_NAME = kv("--rig-name", "TRipo_Rig"); MESH_NAME = kv("--mesh-name", "Body")

bpy.ops.wm.open_mainfile(filepath=BLEND_IN)
import addon_utils
addon_utils.enable("rigify", default_set=True, persistent=True)
meshes0 = [o for o in bpy.data.objects if o.type == 'MESH']
mesh = pick_biggest_mesh(meshes0)   # 按 top 顶点数选, 不按名字 (118 坑)
mesh.name = MESH_NAME
meta = next((o for o in bpy.data.objects
             if o.type == 'ARMATURE' and o.name != RIG_NAME), None)
if meta is None:
    raise RuntimeError("stageA.blend 里找不到 metarig（ARMATURE 对象）")
print(f"[meta] {meta.name}")

# 1) face 子树
bpy.context.view_layer.objects.active = meta
bpy.ops.object.mode_set(mode='EDIT')
mb = meta.data
face_bones = [b.name for b in mb.edit_bones if b.name == "face" or b.name.startswith("face.")]
for nm in face_bones:
    eb = mb.edit_bones.get(nm)
    if eb: mb.edit_bones.remove(eb)
bpy.ops.object.mode_set(mode='OBJECT')
print(f"[face] removed {len(face_bones)}")

# 2) 退化清理
bm = bmesh.new(); bm.from_mesh(mesh.data)
bad_f = [f for f in bm.faces if f.calc_area() < 1e-10]
bmesh.ops.delete(bm, geom=bad_f, context="FACES")
bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.0001)
loose = [v for v in bm.verts if not v.link_faces]
bmesh.ops.delete(bm, geom=loose, context="VERTS")
bm.to_mesh(mesh.data); bm.free(); mesh.data.update()
print(f"[clean] zero-area={len(bad_f)} loose={len(loose)} verts={len(mesh.data.vertices)} polys={len(mesh.data.polygons)}")

# 3) 非流形面删除 (heat 前置, 118)
bpy.context.view_layer.objects.active = mesh; mesh.select_set(True)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='DESELECT')
bpy.ops.mesh.select_non_manifold()
bpy.ops.mesh.delete(type='FACE')
bpy.ops.mesh.remove_doubles(threshold=0.0001)
bpy.ops.object.mode_set(mode='OBJECT')
print(f"[manifold] verts={len(mesh.data.vertices)} polys={len(mesh.data.polygons)}")

# 4) 拆岛 (先于 generate, 121 教训4)
bpy.ops.object.select_all(action='DESELECT'); mesh.select_set(True)
bpy.context.view_layer.objects.active = mesh
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.separate(type='LOOSE')
bpy.ops.object.mode_set(mode='OBJECT')
islands = [o for o in bpy.data.objects if o.type == 'MESH']   # 含原对象=最大岛 (121 教训3)
print(f"[islands] {len(islands)}")

# 5) generate
bpy.ops.object.select_all(action='DESELECT')
meta.select_set(True); bpy.context.view_layer.objects.active = meta
bpy.ops.pose.rigify_generate()
rig = bpy.context.active_object; rig.name = RIG_NAME
print(f"[generate] bones={len(rig.data.bones)} deform={sum(1 for b in rig.data.bones if b.use_deform)}")

# 6) 逐岛 heat + 吸附兜底
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))))
from core.geom import seg_dist  # noqa: E402  （唯一实现在 core/geom.py；原本地副本已删）
to_arm = rig.matrix_world.inverted()
BONES = {b.name: (b.head_local, b.tail_local) for b in rig.data.bones if b.use_deform}
n_snap_isl = 0
for i, isl in enumerate(islands):
    bpy.ops.object.select_all(action='DESELECT')
    isl.select_set(True); rig.select_set(True); bpy.context.view_layer.objects.active = rig
    try:
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
    except Exception as e:
        print(f"[heat {i}] EXC {e}")
    vg_idx = {g.index for g in isl.vertex_groups}
    n = len(isl.data.vertices)
    cov = sum(1 for v in isl.data.vertices if any(gr.weight > 0 for gr in v.groups if gr.group in vg_idx))
    if cov < n:
        n_snap_isl += 1
        gmap = {g.name: g for g in isl.vertex_groups}
        for v in isl.data.vertices:
            if any(gr.weight > 0 for gr in v.groups if gr.group in vg_idx): continue
            p = to_arm @ v.co
            name, dist = min(((nm, seg_dist(p, h, t)) for nm, (h, t) in BONES.items()), key=lambda x: x[1])
            if name not in gmap: gmap[name] = isl.add_vertex_group(name)
            gmap[name].add([v.index], 1.0, "REPLACE")
print(f"[heat] islands={len(islands)} snap_fallback={n_snap_isl}")

# 7) join 全部 mesh → 单网格校验
bpy.ops.object.select_all(action='DESELECT')
for isl in islands: isl.select_set(True)
bpy.context.view_layer.objects.active = islands[0]
bpy.ops.object.join()
body = bpy.context.active_object; body.name = MESH_NAME
leftover = [o.name for o in bpy.data.objects if o.type == 'MESH' and o is not body
            and not o.name.startswith(("WGT-", "VIS-"))]  # WGT-*/VIS-* 是 rigify 自带手感网格, 不算残余
assert not leftover, f"join 后仍有残余网格: {leftover} (121 教训3)"
vg_idx = {g.index for g in body.vertex_groups}
cov = sum(1 for v in body.data.vertices if any(gr.weight > 0 for gr in v.groups if gr.group in vg_idx))
print(f"[join] verts={len(body.data.vertices)} covered={cov}/{len(body.data.vertices)}")

# 8) ≤4 影响
bpy.ops.object.select_all(action='DESELECT')
body.select_set(True); bpy.context.view_layer.objects.active = body
bpy.ops.object.mode_set(mode="WEIGHT_PAINT")
bpy.ops.object.vertex_group_limit_total(limit=4)
bpy.ops.object.mode_set(mode="OBJECT")

# 8.45) 规则表（显式 --rules 才加载；不加载时行为与本文件 10e4ffc 完全一致）
import assetrules
_rules = assetrules.load(kv("--rules"))
_allow = (_rules or {}).get("allow_bones")
_th = (_rules or {}).get("thresholds") or {}
print(f"[rules] {'loaded' if _rules else 'none'} allow={_allow} "
      f"tol={_th.get('tol_mm')} rel={_th.get('rel_tol')}")

# 8.5) 骨架审计闸（docs/1172）：外来骨 / 嫁接 / 权重写在非形变骨 → 拒导出
from rig import rig_audit as ra
_res = ra.audit(rig, {b.name for b in meta.data.bones},
                [o for o in bpy.data.objects if o.type == 'MESH'
                 and not o.name.startswith(("WGT-", "VIS-"))], allow=_allow)
_v = ra.verdict(_res)
print(f"[rig_audit] {_v} foreign={_res['foreign'][:4]} graft={len(_res['grafts'])} dead={len(_res['dead_groups'])}")
if _v.startswith("FAIL"):
    raise RuntimeError(f"骨架审计未过：{_v}；明细 _rigcheck/rig_audit.py，规范 docs/002 §12")

# 8.6) 形变契约闸（docs/1173）：权重声称该走多远，实测必须走多远
from bind import bind_contract as bc
_tol, _tol_src = bc.resolve_tol(_rules, [body])
_c = bc.run(rig, [body], bone="head", deg=10.0, tol_mm=_tol)
print(f"[bind_contract] {_c['verdict']} samples={_c['samples']} mean={_c['mean_mm']}mm bad_ratio={_c['bad_ratio']}")
if _c["verdict"] != "OK":
    raise RuntimeError(f"形变契约未过：{_c}；见 _rigcheck/bind/bind_contract.py")

# 9) 导出 + 保存
bpy.ops.object.select_all(action='DESELECT')
rig.select_set(True); body.select_set(True); bpy.context.view_layer.objects.active = rig
bpy.ops.export_scene.gltf(filepath=GLB_OUT, export_format="GLB", use_selection=True,
                          export_def_bones=True, export_apply=False, export_animations=False,
                          export_skins=True, export_yup=True)
print(f"[export] {GLB_OUT}")
bpy.ops.wm.save_as_mainfile(filepath=BLEND_OUT)
print("[stageb] saved", BLEND_OUT)
