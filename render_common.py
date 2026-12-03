"""render_common.py — 渲染口径单源（灰模 Workbench / 带材质 EEVEE / 正交相机 / 像素读取）

为什么存在（2026-12-03）：此前三支渲染脚本（mesh_render / shot_turnaround / view_compare）
各自复制光照参数，口径靠人工保持一致。view_compare 初版就漏抄了 mesh_render 的
`show_object_outline=False` 和 `render_aa="16"`，正是「复制口径」的分叉风险。
本模块把三支脚本的**共性部分**抽成单源，杜绝后续再分叉。

**只抽共性，不抽差异**：
- 光照/着色架设：灰模 Workbench / 带材质 EEVEE 两套，三支脚本共用
- 正交相机创建：三支脚本都用正交相机，创建逻辑一致
- 像素读取（load_plane）：shot_turnaround / view_compare 拼图前读 PNG 像素，口径一致

**不抽**（三支脚本有意差异）：
- **取景算法**：mesh_render 用角点法 + 非方形分辨率（`--res 800x1000`），
  shot_turnaround/view_compare 用 inplane 跨度 ×1.15 + 方形分辨率（`--size 800`）。
  这是针对不同用途的优化，不强行统一。
- **拼图逻辑**：shot_turnaround 是单版三联，view_compare 是多版+参考图网格，逻辑差异大。

使用方式：
```python
import render_common
render_common.setup_gray_workbench(scene, 800, 800)   # 灰模口径
render_common.setup_tex_eevee(scene, 800, 800)        # 带材质口径
cam, cam_data = render_common.create_ortho_cam(scene, "cam")
arr = render_common.load_plane("path/to/img.png", 800)  # float32 RGBA
```

被 toollint/render-common-mirror 硬检：三支脚本必须 import 本模块，
且不得内联硬编码光照参数（`single_color` / `background_color` 等），只在本模块出现。
"""
import os
import sys
from math import radians

import bpy
import numpy as np

# sys.path 由调用方脚本的 `sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))` 保证


def setup_gray_workbench(scene, size_x=800, size_y=800):
    """灰模 Workbench 口径（唯一消费者：mesh_render.py, view_compare.py）。

    STUDIO 光照 + SINGLE 单色 + 腔体填充 + 暗背景 + 抗锯齿 16。
    参数 1:1 照抄 mesh_render.py:109-128，此后改口径只改这一处。
    """
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = "SINGLE"
    sh.single_color = (0.80, 0.80, 0.82)
    sh.show_cavity = True
    sh.cavity_type = "BOTH"
    sh.curvature_ridge_factor = 1.2
    sh.curvature_valley_factor = 1.2
    sh.show_object_outline = False
    sh.background_type = "VIEWPORT"
    sh.background_color = (0.13, 0.13, 0.15)
    scene.display.render_aa = "16"
    scene.render.resolution_x = size_x
    scene.render.resolution_y = size_y
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"


def setup_tex_eevee(scene, size_x=800, size_y=800):
    """带材质 EEVEE 口径（唯一消费者：shot_turnaround.py, view_compare.py）。

    世界底 0.6 + 太阳 0.6 + Standard 变换不调色。
    参数 1:1 照抄 shot_turnaround.py:80-121，此后改口径只改这一处。
    """
    for eng in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT", "BLENDER_WORKBENCH"):
        try:
            scene.render.engine = eng
            break
        except TypeError:
            continue
    try:
        scene.eevee.taa_render_samples = 8
    except AttributeError:
        pass
    try:
        scene.view_settings.view_transform = "Standard"
    except TypeError:
        pass
    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
        bg.inputs[1].default_value = 0.6
    sun_data = bpy.data.lights.new("sun", "SUN")
    sun_data.energy = 0.6
    sun = bpy.data.objects.new("sun", sun_data)
    scene.collection.objects.link(sun)
    sun.rotation_euler = (radians(50), 0, radians(30))
    scene.render.resolution_x = size_x
    scene.render.resolution_y = size_y
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"


def create_ortho_cam(scene, name="cam"):
    """创建正交相机并设为活动相机，返回 (cam, cam_data)。"""
    cam_data = bpy.data.cameras.new(name)
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new(name, cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam, cam_data


def load_plane(path, target_h):
    """从 PNG 读回像素，按目标高度缩放，返回 float32 RGBA (H,W,4)，值域 0~1。

    用 bpy.data.images.load + foreach_get 读像素（与 shot_turnaround 同口径）——
    不用 PIL，因为 PIL 不在 Blender 的 sys.path 内（Blender 自带 numpy）。
    缩放用 numpy 最近邻（参考图是立绘，尺寸对齐为主，非像素级精确）。
    最终拼图写回 bpy.data.images 用 foreach_set，必须保持 float32（shot_turnaround 口径）。

    唯一消费者：shot_turnaround.py, view_compare.py。
    """
    img = bpy.data.images.load(os.path.abspath(path), check_existing=True)
    w0, h0 = img.size
    if h0 == 0:
        raise RuntimeError(f"空图像 {path}")
    if h0 != target_h:
        w1 = max(1, int(round(w0 * target_h / h0)))
    else:
        w1 = w0
    buf = np.empty(w0 * h0 * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    arr = buf.reshape(h0, w0, 4)
    if w1 == w0 and h0 == target_h:
        return arr
    ys = np.linspace(0, h0 - 1, target_h).astype(int)
    xs = np.linspace(0, w0 - 1, w1).astype(int)
    return arr[np.ix_(ys, xs)].copy()
