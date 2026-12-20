"""weight_xfer.py — 零重绑「搬权重」：新网格 ← 旧 blend 已绑网格（莲 2026-12-02 实测的通用化）。

判据出处：AGENTS 死路表「骨架是负担，权重才是值」+ docs/722 分流（same/near 件免重绑）。
流程：开旧 blend（REST 位）→ 导新焊件 → 轴差四候选最近点择优（朝向别靠眼睛）→
按**组名**搬权重（顶点组索引 ≠ 骨序，AGENTS 硬规矩）→ 换 mesh 接原 armature 修改器与父级 →
出 GLB（只选 mesh+rig，def 骨）。缺权顶点只报数不吸附，uncovered 比例高就该怀疑不同批网格。

用法（cwd 主仓根）：
    blender -b --factory-startup --python tools/weight/weight_xfer.py -- \
        --blend <旧.blend> --obj <焊后新.obj> --glb <出.glb> [--save <出.blend>] \
        [--old-mesh 名] [--maxdist 0.010]
"""
import os
import sys

import bpy
from mathutils import kdtree, Matrix

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
import riglib  # clear_pose 单源
from core.geom import build_kdtree  # noqa: E402

argv = _argv()


def flag(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


BLEND, NEW_OBJ, GLB = flag("--blend"), flag("--obj"), flag("--glb")
SAVE = flag("--save")
OLD_MESH = flag("--old-mesh")
MAXDIST = float(flag("--maxdist", "0.010"))
# Blender 后台 CWD 不可靠：入口一律绝对化
import os as _os
BLEND = _os.path.abspath(BLEND) if BLEND else None
NEW_OBJ = _os.path.abspath(NEW_OBJ) if NEW_OBJ else None
GLB = _os.path.abspath(GLB) if GLB else None
SAVE = _os.path.abspath(SAVE) if SAVE else None

if not BLEND or not NEW_OBJ or not GLB:
    print("XFER|usage: --blend x.blend --obj y.obj --glb z.glb [--save s.blend]")
    sys.exit(2)

bpy.ops.wm.open_mainfile(filepath=BLEND)
for o in bpy.data.objects:
    if o.type == 'ARMATURE':
        riglib.clear_pose(o, keep_mode=True)  # --save 会存回 .blend → keep_mode=True（147 §五 B10：默认改 XYZ 会杀死四元数键）

# 旧件选择：优先「挂着有效 armature 修改器」的最大件——
# 生成端残留件常同数据名并存（碧蓝实测：多 488 点的废件抢了 max，modifier.object=None），
# 只按顶点数选会把新件搬到空绑残留上。
def _bound(o):
    return any(m.type == 'ARMATURE' and m.object for m in o.modifiers)
cands = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.vertex_groups) and len(o.data.polygons)]
bound = [o for o in cands if _bound(o)]
if bound:
    cands = bound
if not cands:
    print("XFER|NO_SKINNED_MESH")
    sys.exit(1)
old = next((o for o in cands if o.name == OLD_MESH), None) if OLD_MESH \
    else max(cands, key=lambda o: len(o.data.vertices))
if old is None:
    print("XFER|OLD_MESH_NOT_FOUND %s (有: %s)" % (OLD_MESH, [o.name for o in cands]))
    sys.exit(1)
rig = next((m.object for m in old.modifiers if m.type == 'ARMATURE' and m.object), None)
if rig is None:
    rigs = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    rig = max(rigs, key=lambda a: len(a.data.bones)) if rigs else None
print("XFER|old=%s verts=%d groups=%d rig=%s" % (
    old.name, len(old.data.vertices), len(old.vertex_groups), rig and rig.name))

_before = set(bpy.data.objects)
bpy.ops.wm.obj_import(filepath=NEW_OBJ)
# 只认导入后新增的对象：旧场景件（Body 等）混进 join = 把新件并进旧网格，全链读数作废
fresh = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.data.polygons)
         and o not in _before and o.name in bpy.context.view_layer.objects]
if not fresh:
    print("XFER|NO_IMPORTED_MESH")
    sys.exit(1)
bpy.ops.object.select_all(action='DESELECT')
for m in fresh:
    m.select_set(True)
bpy.context.view_layer.objects.active = max(fresh, key=lambda o: len(o.data.polygons))
if len(fresh) > 1:
    bpy.ops.object.join()
new = bpy.context.view_layer.objects.active
if new == old:
    print("XFER|ABORT new==old")
    sys.exit(1)
new.name = old.name + "_PBR"

src, tgt = old.data, new.data

# 旧件世界坐标建树；新件先试 Z 轴四候选旋转（docs/722 实测族常数 Z90，仍跑全族不靠目视）
kt = build_kdtree(old.matrix_world @ v.co for v in src.vertices)

PI2, PI = 1.5707963267948966, 3.141592653589793
cand_rots = {'0': Matrix.Identity(3),
             'Z90': Matrix.Rotation(PI2, 3, 'Z'),
             'Z180': Matrix.Rotation(PI, 3, 'Z'),
             'Z-90': Matrix.Rotation(-PI2, 3, 'Z')}
best, best_hit = None, -1
for tag, rot in cand_rots.items():
    hit = sum(1 for v in tgt.vertices if kt.find((rot.to_4x4() @ (new.matrix_world @ v.co)))[2] <= MAXDIST)
    print("PICK|%s matched=%d/%d" % (tag, hit, len(tgt.vertices)))
    if hit > best_hit:
        best, best_hit = tag, hit
print("PICK|winner=%s matched=%d" % (best, best_hit))

# 把胜出旋转烘进新件局部系，再对齐旧件世界变换 → 后续都在同一空间比
rot3 = cand_rots[best]
for v in tgt.vertices:
    v.co = rot3 @ (new.matrix_world.to_3x3() @ v.co)
new.matrix_world = old.matrix_world.copy()
tgt.update()

to_old = old.matrix_world.inverted() @ new.matrix_world  # 新件顶点 → 旧件局部空间
by_group = {g.name: [] for g in old.vertex_groups}
moved = uncovered = 0
for v in tgt.vertices:
    _co, idx, dist = kt.find(to_old @ v.co)
    if dist > MAXDIST:
        uncovered += 1
        continue
    moved += 1
    for ge in src.vertices[idx].groups:  # 按名字搬，不靠组索引
        if ge.weight > 0:
            by_group[old.vertex_groups[ge.group].name].append((v.index, ge.weight))

tgt_g = new.vertex_groups
for name, pairs in by_group.items():
    if not pairs:
        continue
    vg = tgt_g.get(name) or tgt_g.new(name=name)
    buckets = {}  # 同权值合批 add，省 25k×组 次调用
    for vid, w in pairs:
        buckets.setdefault(round(w, 4), []).append(vid)
    for w, vids in buckets.items():
        vg.add(vids, w, 'ADD')
tgt.update()
print("XFER|old_verts=%d new_verts=%d moved=%d uncovered=%d groups=%d" % (
    len(src.vertices), len(tgt.vertices), moved, uncovered, len(tgt_g)))

# 归一化：最近点继承后逐顶点和可能不为 1
bpy.context.view_layer.objects.active = new
bpy.ops.object.select_all(action='DESELECT')
new.select_set(True)
bpy.ops.object.vertex_group_normalize_all(lock_active=False)

# 换绑：接原修改器与父级，旧件移出场景（blend 只另存试验件，主文件不动）
for m in list(old.modifiers):
    if m.type == 'ARMATURE':
        t = new.modifiers.new(m.name, 'ARMATURE')
        t.object = m.object
        t.use_vertex_groups = m.use_vertex_groups
new.parent = old.parent
new.matrix_parent_inverse = old.matrix_parent_inverse.copy()
new.location, new.rotation_euler, new.scale = old.location, old.rotation_euler, old.scale
bpy.data.objects.remove(old, do_unlink=True)

bpy.ops.object.select_all(action='DESELECT')
new.select_set(True)
if rig:
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
else:
    bpy.context.view_layer.objects.active = new

if GLB:
    bpy.ops.export_scene.gltf(filepath=GLB, export_format='GLB', use_selection=True,
                              export_skins=True, export_yup=True, export_animations=False,
                              export_def_bones=True)
    print("XFER|glb", GLB)
if SAVE:
    bpy.ops.wm.save_as_mainfile(filepath=SAVE)
    print("XFER|blend", SAVE)
