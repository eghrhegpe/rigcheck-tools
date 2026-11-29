"""指针件正面方向四联图（+X/-X/+Y/-Y，带贴图），用于核对「骨架说的朝向 = 网格实际朝向」。"""
import bpy, os, sys
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import pick_biggest_mesh  # noqa: E402  （主网格挑选唯一实现）

ROOT = sys.argv[sys.argv.index("--") + 1:][0]
JOBS = [
    ("congyu", "千恋万花-丛雨/绑定成品/congyu_sym_animated.glb"),
    ("fangnai", "千恋万花-朝武芳乃/绑定成品/fangnai_sym_animated.glb"),
    ("luhua", "千恋万花-马庭芦花/绑定成品/luhua_sym_animated.glb"),
    ("matsuri", "千恋万花-常陆茉子/绑定成品/matsuri_tripo_animated.glb"),
]
OUT = os.path.join(ROOT, "_rigcheck/reports/frame_check")
os.makedirs(OUT, exist_ok=True)
RES = 420

for tag, rel in JOBS:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=os.path.join(ROOT, rel))
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = "MATERIAL"
    sh.studio_light = "studio.sl"
    scene.render.film_transparent = False
    scene.world = bpy.data.worlds.new("W")
    scene.world.color = (0.92, 0.92, 0.92)
    scene.render.resolution_x = RES
    scene.render.resolution_y = RES

    meshes = [o for o in scene.objects if o.type == "MESH" and len(o.data.vertices) > 100]
    mesh = pick_biggest_mesh(meshes)
    for o in scene.objects:
        o.hide_render = o.type != "MESH" or len(o.data.vertices) <= 100
    co = np.empty(len(mesh.data.vertices) * 3)
    mesh.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    zmin, zmax = float(co[:, 2].min()), float(co[:, 2].max())
    center = co[(co[:, 2] > zmin + 0.6 * (zmax - zmin))].mean(axis=0)

    cam_data = bpy.data.cameras.new("C")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = (zmax - zmin) * 1.05
    cam = bpy.data.objects.new("C", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    for vtag, d in (("plusX", (1, 0, 0)), ("minusX", (-1, 0, 0)),
                    ("plusY", (0, 1, 0)), ("minusY", (0, -1, 0))):
        cam.location = Vector(center) + Vector(d) * 4.0
        cam.rotation_euler = (-Vector(d)).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = os.path.join(OUT, "%s_%s.png" % (tag, vtag))
        bpy.ops.render.render(write_still=True)
    print("RENDERED", tag)

# 拼四联图
from PIL import Image
for tag, _ in JOBS:
    sheet = Image.new("RGB", (RES * 2, RES * 2), (255, 255, 255))
    for i, vtag in enumerate(("plusX", "minusX", "plusY", "minusY")):
        im = Image.open(os.path.join(OUT, "%s_%s.png" % (tag, vtag))).convert("RGB")
        sheet.paste(im, ((i % 2) * RES, (i // 2) * RES))
    sheet.save(os.path.join(OUT, "sheet_%s.png" % tag))
    print("SHEET", tag)
