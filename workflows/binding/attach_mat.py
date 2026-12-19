"""attach_mat.py — 把 Tripo 打包 MTL 的 PBR 材质接到已绑网格上，出带贴图 GLB。

私有副本收敛（原三份：丛雨校服/神刀服、芳乃居家服 .work/bind_test/，两份实测缺陷已修，见莲
`说明.md` §零重绑 2026-12-02）：
  1. normal 原来只认 `map_Kn`，Tripo 打包UV 包实际写 `map_Bump -bm 1.0 xx.jpg` →
     现 Kn/Bump 二选一都接，且走 NormalMap 节点；路径取行内最后一个非 flag token。
  2. 导出原来不限选择集（GLB 混进 Metarig/WGT，nodes 366 vs 75）→
     现 `use_selection=True`，只选 mesh + 其 armature。
粗糙度/金属度走 `map_Pr`/`map_Pm`（Non-Color）。多 newmtl 段时接第一段含 map_Kd 的，
其余打日志不猜。

用法（cwd 主仓根）：
    blender -b --factory-startup --python _rigcheck/attach_mat.py -- \
        --blend <in.blend> --mtl <x.mtl 或所在目录> --glb <out.glb> [--mesh 名] [--anim]
        [--exclude-bone 名 ...]   # 对齐旧指针 skin 骨集（碧蓝实测：neutral_bone 回皮肤 → Z 扭恶化倍）
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
import os
import sys

import bpy

argv = _argv()


def flag(name, default=None):
    return argv[argv.index(name) + 1] if name in argv else default


BLEND, MTL, GLB = flag("--blend"), flag("--mtl"), flag("--glb")
# Blender 后台 CWD 不可靠：入口一律绝对化（AGENTS 路径规矩的脚本侧防线）
BLEND = os.path.abspath(BLEND) if BLEND else None
GLB = os.path.abspath(GLB) if GLB else None
MTL = os.path.abspath(MTL) if MTL else None
MESH = flag("--mesh")
ANIM = "--anim" in argv

if not BLEND or not MTL or not GLB:
    print("ATTACH|usage: --blend x.blend --mtl y.mtl|dir --glb z.glb [--mesh 名] [--anim]")
    sys.exit(2)

mtl_dir = MTL if os.path.isdir(MTL) else os.path.dirname(os.path.abspath(MTL))
mtl_path = MTL if MTL.endswith(".mtl") else next(
    (os.path.join(mtl_dir, f) for f in sorted(os.listdir(mtl_dir)) if f.endswith(".mtl")), None)
if not mtl_path or not os.path.isfile(mtl_path):
    print("ATTACH|MTL_NOT_FOUND", MTL)
    sys.exit(1)

FLAG_ARGS = {"-s": 3, "-bm": 1, "-o": 3, "-t": 2, "-mm": 2, "-type": 2}


def mtl_value(tokens):
    """map_* 行的路径：跳过 flag 与其参数，取最后一个非 flag token。"""
    skip = 0
    path = None
    for t in tokens:
        if skip:
            skip -= 1
            continue
        if t in FLAG_ARGS or (t.startswith("-") and t not in ("--",)):
            skip = FLAG_ARGS.get(t, 1)
            continue
        path = t
    if path and not os.path.isabs(path):
        path = os.path.normpath(os.path.join(mtl_dir, path.replace("/", os.sep)))
    return path


slots = {}
cur = None
with open(mtl_path, encoding="utf-8", errors="replace") as f:
    for line in f:
        p = line.split()
        if not p:
            continue
        if p[0] == "newmtl":
            cur = p[1]
            slots[cur] = {}
        elif cur and p[0] in ("map_Kd", "map_Kn", "map_Bump", "map_Pr", "map_Pm", "map_Ps"):
            slots[cur][p[0]] = mtl_value(p[1:])

cand = next((v for v in slots.values() if "map_Kd" in v), None)
if cand is None:
    print("ATTACH|NO_MAP_KD in", mtl_path, "slots=", list(slots))
    sys.exit(1)
if sum(1 for v in slots.values() if "map_Kd" in v) > 1:
    print("ATTACH|WARN multi-material slots, took first")

bpy.ops.wm.open_mainfile(filepath=BLEND)
# 选件与 xfer_weights 同规矩：优先「挂着有效 armature 修改器」的最大件——
# 生成端空绑残留件常比正件多几个点且自带顶点组（碧蓝实测 27,752 vs 27,751），裸 max 会接错件
def _bound(o):
    return any(m.type == 'ARMATURE' and m.object for m in o.modifiers)
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and len(o.data.polygons) and len(o.vertex_groups)]
bound = [o for o in meshes if _bound(o)]
if bound:
    meshes = bound
if not meshes:
    print("ATTACH|NO_SKINNED_MESH")
    sys.exit(1)
mesh = next((o for o in meshes if o.name == MESH), None) if MESH \
    else max(meshes, key=lambda o: len(o.data.vertices))

mat = bpy.data.materials.new("tripo_pbr")
mat.use_nodes = True
nt = mat.node_tree
nt.nodes.clear()
out = nt.nodes.new('ShaderNodeOutputMaterial')
bsdf = nt.nodes.new('ShaderNodeBsdfPrincipled')
nt.links.new(bsdf.outputs['BSDF'], out.inputs['Surface'])


def img_node(path, colorspace):
    tx = bpy.data.images.load(path, check_existing=True)
    tx.colorspace_settings.name = colorspace
    n = nt.nodes.new('ShaderNodeTexImage')
    n.image = tx
    return n


nt.links.new(img_node(cand['map_Kd'], 'sRGB').outputs['Color'], bsdf.inputs['Base Color'])
nrm = cand.get('map_Kn') or cand.get('map_Bump')
if nrm:
    nm = nt.nodes.new('ShaderNodeNormalMap')
    nt.links.new(img_node(nrm, 'Non-Color').outputs['Color'], nm.inputs['Color'])
    nt.links.new(nm.outputs['Normal'], bsdf.inputs['Normal'])
if 'map_Pr' in cand:
    nt.links.new(img_node(cand['map_Pr'], 'Non-Color').outputs['Color'], bsdf.inputs['Roughness'])
if 'map_Pm' in cand:
    nt.links.new(img_node(cand['map_Pm'], 'Non-Color').outputs['Color'], bsdf.inputs['Metallic'])
print("ATTACH|slots: bc=%s nrm=%s mr=%s" % ('map_Kd' in cand, bool(nrm),
      'map_Pr' in cand and 'map_Pm' in cand))

mesh.data.materials.clear()
mesh.data.materials.append(mat)

rig = next((m.object for m in mesh.modifiers if m.type == 'ARMATURE' and m.object), None)
if rig is None:
    # RIG_NO_SKIN 同族：无骨导出宁可炸，不可静默出「看着成功」的静态件
    print("ATTACH|NO_ARMATURE_MOD on", mesh.name)
    sys.exit(1)
EXCL = [argv[i + 1] for i, a in enumerate(argv) if a == "--exclude-bone" and i + 1 < len(argv)]
for bn in EXCL:
    b = rig.data.bones.get(bn)
    if b and b.use_deform:
        b.use_deform = False
        print("ATTACH|deform-off", bn)
    elif b is None:
        print("ATTACH|WARN no such bone", bn)
bpy.ops.object.select_all(action='DESELECT')
mesh.select_set(True)
if rig:
    rig.select_set(True)
    bpy.context.view_layer.objects.active = rig
else:
    bpy.context.view_layer.objects.active = mesh

bpy.ops.export_scene.gltf(filepath=GLB, export_format='GLB', use_selection=True,
                          export_skins=True, export_yup=True,
                          export_animations=ANIM, export_def_bones=True,
                          export_image_format='AUTO')
print("ATTACH|done ->", GLB)
