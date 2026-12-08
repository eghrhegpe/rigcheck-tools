"""指针件正面方向四联图（+X/-X/+Y/-Y，带贴图），用于核对「骨架说的朝向 = 网格实际朝向」。"""
import bpy, os, sys
import numpy as np
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import pick_biggest_mesh  # noqa: E402  （主网格挑选唯一实现）
import render_common as RC  # noqa: E402  出图出口/守门（docs/1164）
import shotlib as S  # noqa: E402  出图清单（manifest：机位/来源）
from shotlib import frame_span  # noqa: E402  取景尺寸唯一实现（docs/1165）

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
    # glTF 导入会带旋转/缩放，局部 co 直接当世界用会整体错位（2026-12-08 守门抓到外接框 0..108/420）
    mw = np.array(mesh.matrix_world)
    co = co @ mw[:3, :3].T + mw[:3, 3]
    zmin, zmax = float(co[:, 2].min()), float(co[:, 2].max())
    dx = float(co[:, 0].max() - co[:, 0].min())
    dy = float(co[:, 1].max() - co[:, 1].min())
    # 相机对准整件 bbox 中心（原来用头部均值，画幅却按全身取——主体被挤到左上角，
    # 2026-12-08 接守门时被 assert_framed 抓到：x 0..103 / 420、y 0..137 / 420 触 left/top）
    center = (co.min(axis=0) + co.max(axis=0)) / 2.0

    cam_data = bpy.data.cameras.new("C")
    cam_data.type = "ORTHO"
    # 取景尺寸委托 frame_span（1165）：方形 420×420，aspect=1.0；宽件不再被按身高裁掉
    cam_data.ortho_scale = frame_span(max(dx, dy), zmax - zmin, 1.0, mult=1.05)
    cam = bpy.data.objects.new("C", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    for vtag, d in (("plusX", (1, 0, 0)), ("minusX", (-1, 0, 0)),
                    ("plusY", (0, 1, 0)), ("minusY", (0, -1, 0))):
        cam.location = Vector(center) + Vector(d) * 4.0
        cam.rotation_euler = (-Vector(d)).to_track_quat("-Z", "Y").to_euler()
        path = os.path.join(OUT, "%s_%s.png" % (tag, vtag))
        RC.render_to(scene, path)   # 出图守门
        try:
            S.stamp(OUT, [path], "asset_facing_sheets", 1, cam=cam, view=vtag,
                    pose="as-saved", res=(RES, RES), extra={"source": os.path.join(ROOT, rel)})
        except Exception as e:
            print("STAMP_ERROR %s（清单缺失，shot_audit 会判来历不明）" % e)
    print("RENDERED", tag)

# 拼四联图 —— Blender 内没有 PIL（2026-12-08 实测：本段此前一直静默失败，只出 4 张单图）
from shotlib import read_png  # noqa: E402  读 PNG 唯一实现（走 bpy）
for tag, _ in JOBS:
    tiles = [read_png(os.path.join(OUT, "%s_%s.png" % (tag, v))) for v in
             ("plusX", "minusX", "plusY", "minusY")]
    top = np.concatenate([tiles[0], tiles[1]], axis=1)
    bot = np.concatenate([tiles[2], tiles[3]], axis=1)
    sheet = np.concatenate([top, bot], axis=0)          # 自上而下（read_png 已翻转）
    h, w = sheet.shape[:2]
    out_path = os.path.join(OUT, "sheet_%s.png" % tag)
    img = bpy.data.images.new("sheet_%s" % tag, width=w, height=h, alpha=True)
    img.pixels.foreach_set(sheet[::-1].astype(np.float32).ravel())   # bpy 自下而上
    img.filepath_raw = out_path
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)
    try:
        S.stamp(OUT, [out_path], "asset_facing_sheets", 1, view="sheet(%s)" % tag,
                pose="as-saved", res=(w, h),
                extra={"source": os.path.join(ROOT, dict(JOBS)[tag]),
                       "derived_from": [os.path.join(OUT, "%s_%s.png" % (tag, v))
                                         for v in ("plusX", "minusX", "plusY", "minusY")]})
    except Exception as e:
        print("STAMP_ERROR %s" % e)
    print("SHEET", tag)
