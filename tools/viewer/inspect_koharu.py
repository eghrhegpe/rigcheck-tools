"""用 blender -b 体检鞍马小春四边面版：拓扑统计 + 灰模三视角渲染。"""
import bpy, bmesh, json, os, math
import sys
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402

D = os.environ.get("KOHARU_DIR") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "千恋万花-鞍马小春")
SRC = os.path.join(D, '鞍马小春_四边面测试_OBJ.zip')
GLB = os.path.join(D, '鞍马小春_四边面测试.glb')
OBJ = os.path.join(D, '_objcheck_quad', 'model.obj')
REPORT = os.path.join(D, 'blender_check.json')

# 先从 zip 解出 OBJ（保留真四边面拓扑）
import zipfile
os.makedirs(os.path.dirname(OBJ), exist_ok=True)
with zipfile.ZipFile(SRC) as z:
    names = z.namelist()
    objname = [n for n in names if n.endswith('.obj')][0]
    z.extract(objname, os.path.dirname(OBJ))
    extracted = os.path.join(os.path.dirname(OBJ), objname)
    if not os.path.exists(OBJ):
        os.rename(extracted, OBJ)
    # 贴图也解出来
    for n in names:
        if n.endswith('.png'):
            z.extract(n, os.path.dirname(OBJ))

bpy.ops.object.select_all(action='SELECT')
bpy.ops.object.delete(use_global=False)
bpy.ops.wm.obj_import(filepath=OBJ)

meshes = [o for o in bpy.context.scene.objects if o.type == 'MESH']
# OBJ 是 Y-up；绕 X 转 +90° 让高度轴落到 Z（与 GLB/Blender 一致）
for o in meshes:
    o.rotation_euler.x = math.radians(90)
    o.location = (0, 0, 0)
bpy.context.view_layer.update()
report = {'source': OBJ, 'meshes': len(meshes), 'objects': []}
for obj in meshes:
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table(); bm.faces.ensure_lookup_table()

    # 面顶点数分布
    face_dist = {}
    for f in bm.faces:
        n = len(f.verts); face_dist[n] = face_dist.get(n, 0) + 1

    # 非流形 / 边界边
    boundary = sum(1 for e in bm.edges if len(e.link_faces) == 1)
    nonmanifold = sum(1 for e in bm.edges if len(e.link_faces) > 2)

    # 连通分量（壳数）
    seen = set(); comps = []
    for v in bm.verts:
        if v.index in seen: continue
        stack = [v]; seen.add(v.index); cnt = 0
        while stack:
            cur = stack.pop(); cnt += 1
            for e in cur.link_edges:
                nv = e.other_vert(cur)
                if nv.index not in seen:
                    seen.add(nv.index); stack.append(nv)
        comps.append(cnt)
    comps.sort(reverse=True)

    # 顶点度数分布（规则的四边网格度数应集中在 4 附近）
    valence = {}
    for v in bm.verts:
        d = len(v.link_edges); valence[d] = valence.get(d, 0) + 1

    # 包围盒
    xs = [v.co.x for v in bm.verts]; ys = [v.co.y for v in bm.verts]; zs = [v.co.z for v in bm.verts]
    bbox = [round(min(xs),4), round(max(xs),4), round(min(ys),4), round(max(ys),4), round(min(zs),4), round(max(zs),4)]

    report['objects'].append({
        'name': obj.name,
        'verts': len(bm.verts), 'edges': len(bm.edges), 'faces': len(bm.faces),
        'face_vertices': face_dist,
        'boundary_edges': boundary, 'nonmanifold_edges': nonmanifold,
        'components': len(comps), 'component_sizes': comps[:20],
        'valence': dict(sorted(valence.items())),
        'bbox_xmin_xmax_ymin_ymax_zmin_zmax': bbox,
    })
    bm.free()

write_json(REPORT, report, indent=2)
print('REPORT ' + REPORT, flush=True)
for o in report['objects']:
    print('OBJ', o['name'], 'verts', o['verts'], 'faces', o['faces'], 'face_dist', o['face_vertices'],
          'shells', o['components'], 'boundary', o['boundary_edges'], 'nonmanifold', o['nonmanifold_edges'], flush=True)

# 灰模三视角渲染
scene = bpy.context.scene
scene.render.engine = 'BLENDER_WORKBENCH'
scene.display.shading.light = 'STUDIO'
scene.display.shading.studio_light = 'paint.sl'
scene.display.shading.color_type = 'MATERIAL'
scene.display.shading.show_shadows = True
scene.display.shading.show_cavity = True
scene.render.resolution_x = 600
scene.render.resolution_y = 800
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = 'PNG'
scene.render.film_transparent = False
world = bpy.data.worlds.new('Gray') if not scene.world else scene.world
scene.world = world
world.color = (0.15, 0.15, 0.15)

# 统一材质为浅灰
for obj in meshes:
    mat = bpy.data.materials.new('InspectGray')
    mat.diffuse_color = (0.75, 0.75, 0.78, 1)
    obj.data.materials.clear()
    obj.data.materials.append(mat)

# 相机
cam_data = bpy.data.cameras.new('InspectCam')
cam = bpy.data.objects.new('InspectCam', cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
cam_data.type = 'ORTHO'
cam_data.ortho_scale = 2.5

# 目标：模型包围盒中心（用世界坐标，旋转后）
allv = [o.matrix_world @ v.co for o in meshes for v in o.data.vertices]
cx = (min(v.x for v in allv)+max(v.x for v in allv))/2
cy = (min(v.y for v in allv)+max(v.y for v in allv))/2
cz = (min(v.z for v in allv)+max(v.z for v in allv))/2
height = max(v.z for v in allv)-min(v.z for v in allv)
cam_data.ortho_scale = height * 1.25
target = Vector((cx, cy, cz))
dist = 5

views = {
    'front': (0, -1, 0),
    'side': (1, 0, 0),
    'back': (0, 1, 0),
}
for name, direction in views.items():
    d = Vector(direction)
    cam.location = target + d * dist
    cam.rotation_euler = (target - cam.location).to_track_quat('-Z', 'Y').to_euler()
    scene.render.filepath = os.path.join(D, f'blender_灰模_{name}.png')
    bpy.ops.render.render(write_still=True)
    print('RENDER ' + scene.render.filepath, flush=True)
print('BLENDER_CHECK_DONE', flush=True)
