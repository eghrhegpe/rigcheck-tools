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
from tools.viewer import render_common
render_common.setup_gray_workbench(scene, 800, 800)   # 灰模口径
render_common.setup_tex_eevee(scene, 800, 800)        # 带材质口径
cam, cam_data = render_common.create_ortho_cam(scene, "cam")
arr = render_common.load_plane("path/to/img.png", 800)  # float32 RGBA
```

被 toollint/render-common-mirror 硬检：三支脚本必须 import 本模块，
且不得内联硬编码光照参数（`single_color` / `background_color` 等），只在本模块出现。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                                      # 族内互引
import os
import sys
from math import radians

try:            # 纯色带/取景函数要能在系统 python 下单测（bpy 只在 Blender 内有）
    import bpy
except ModuleNotFoundError:      # pragma: no cover
    bpy = None
import numpy as np

# sys.path 由调用方脚本的 `sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))` 保证


def setup_gray_workbench(scene, size_x=800, size_y=800, color_type="SINGLE",
                         background=(0.13, 0.13, 0.15), cavity=True, aa="16"):
    """灰模 Workbench 口径（消费者：mesh_render / view_compare / section_compare）。

    STUDIO 光照 + SINGLE 单色 + 腔体填充 + 暗背景 + 抗锯齿 16。
    参数 1:1 照抄 mesh_render.py:109-128，此后改口径只改这一处。

    `color_type="OBJECT"` 给「要按物体色区分」的场景用（切面：封口红、其余灰）；
    此时 `cavity=False, aa=None` 由 `setup_section_workbench` 传入，保持切面图历史观感
    （腔体描边会把 5mm 级的撕裂尖刺边缘加粗，切面图靠的正是尖刺轮廓）。
    """
    scene.render.engine = "BLENDER_WORKBENCH"
    sh = scene.display.shading
    sh.light = "STUDIO"
    sh.color_type = color_type
    sh.single_color = (0.80, 0.80, 0.82)
    sh.show_cavity = bool(cavity)
    if cavity:
        sh.cavity_type = "BOTH"
        sh.curvature_ridge_factor = 1.2
        sh.curvature_valley_factor = 1.2
    sh.show_object_outline = False
    sh.background_type = "VIEWPORT"
    sh.background_color = tuple(background)
    if aa:
        scene.display.render_aa = aa
    scene.render.resolution_x = size_x
    scene.render.resolution_y = size_y
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"


def _envf(name, default):
    """读 float 环境变量；缺省或解析失败回落到 default（不因一个笔误换掉整条口径）。"""
    try:
        return float(os.environ.get(name, default))
    except (TypeError, ValueError):
        return float(default)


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
    # R45 试运行（2026-12-05）：底/太阳可临时覆盖，用于同机位前后对比；
    # 不设环境变量时与此前的口径逐位相同（0.6 / 0.6）。
    bg_strength = _envf("RIGCHECK_WORLD_BG", 0.6)
    sun_energy = _envf("RIGCHECK_SUN", 0.6)
    # 深底合成（R45 试验）：底色不参与照明，主体亮度保持不变，只把透明区填成指定灰。
    # RIGCHECK_BG_FILL=0.16（sRGB 近似 #2a2a2e 的线性值）时才会开。
    paint = os.environ.get("RIGCHECK_BG_FILL", "").strip()
    if paint:
        try:
            scene.render.film_transparent = True
        except AttributeError:
            pass
    world = bpy.data.worlds.get("World") or bpy.data.worlds.new("World")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs[0].default_value = (1.0, 1.0, 1.0, 1.0)
        bg.inputs[1].default_value = bg_strength
    sun_data = bpy.data.lights.new("sun", "SUN")
    sun_data.energy = sun_energy
    sun = bpy.data.objects.new("sun", sun_data)
    scene.collection.objects.link(sun)
    sun.rotation_euler = (radians(50), 0, radians(30))
    scene.render.resolution_x = size_x
    scene.render.resolution_y = size_y
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"


def _asset_of(path):
    """取 `rigcheck-assets/<资产>/<服装>/…` 或 `rigcheck-dist/<资产>/<服装>/…` 里的两级。

    返回 (资产, 服装)；不在六仓布局里返回 ("", "")。用目录名比对而不是「共享路径段计数」——
    后者会把仓库公共前缀（/home/user/dev/AI-3d-model-library）也算成共享，等于不设防
    （2026-12-05 实测：小春和服被接到丛雨和服的同名通用图，渲出来一片花屏）。
    """
    parts = path.replace("\\", "/").split("/")
    for i, seg in enumerate(parts):
        if seg in ("rigcheck-dist", "rigcheck-assets") and i + 2 < len(parts):
            return parts[i + 1], parts[i + 2]
    return "", ""


def relink_missing_images(root=None, verbose=True):
    """把「指针还在、文件不在」的贴图接回资产仓（R45，2026-12-05 实测）。

    dist 里的绑定工程 blend 用相对路径引生成源（`//../../生成源（tripo-p2）/智能网格/x.jpg`），
    搬到 rigcheck-dist 后那个兄弟目录不存在 → `bpy.data.images[..].size == (0, 0)`，
    Blender 缺图按**洋红**渲，于是「三视图全是品红」。不是没渲贴图，是图没接上。

    同名件不止一个时（资产仓实测 24 个文件名重名：`texture_pbr_20250901.png` 10 处、
    `front.png` 18 处），按「与 blend 所在路径共享的目录段最多」取，并在有歧义时打印候选数；
    仍无同名件就留着缺（不猜、不换别的图）。返回接回的张数。
    """
    base = root or os.environ.get("RIGCHECK_ASSET_ROOT", "") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))), "rigcheck-assets")
    missing = [i for i in bpy.data.images
               if i.source == "FILE" and i.filepath and 0 in tuple(i.size)]
    if not missing:
        return 0
    index = {}
    for dp, dns, fns in os.walk(base):
        dns[:] = [d for d in dns if d not in (".git", "node_modules", "__pycache__")]
        for fn in fns:
            if fn.lower().endswith((".jpg", ".jpeg", ".png", ".tga", ".exr", ".tif", ".tiff")):
                index.setdefault(fn, []).append(os.path.join(dp, fn))
    mine = _asset_of(bpy.data.filepath)
    fixed = 0
    for img in missing:
        cands = index.get(os.path.basename(img.filepath), [])
        if not cands:
            if verbose:
                print(f"RELINK 缺图无同名件：{img.filepath}")
            continue
        # 同名件必须与本 blend **同一资产**才算候选，服装相同优先。
        # 通用命名图（`texture_pbr_20250901.png` 仓里有 10 份）跨资产借会张冠李戴。
        if mine[0]:
            same = [c for c in cands if _asset_of(c)[0] == mine[0]]
            same_g = [c for c in same if _asset_of(c)[1] == mine[1]]
            if same_g:
                same = same_g
            if not same:
                if verbose:
                    print(f"RELINK 跳过 {os.path.basename(img.filepath)}：{len(cands)} 处同名"
                          f"但无本资产件（不跨资产借图）")
                continue
            if verbose and len(cands) > len(same):
                print(f"RELINK {os.path.basename(img.filepath)}：{len(cands)} 处同名里"
                      f"只有 {len(same)} 处本资产，取其一")
            cands = same
        img.filepath = cands[0]
        img.reload()
        fixed += 1
        if verbose and len(cands) == 1:
            print(f"RELINK {os.path.basename(img.filepath)} ← {cands[0]}")
    print(f"RELINK {fixed}/{len(missing)} 张贴图接回（根 {base}）")
    return fixed


def composite_over(path, fill=0.16):
    """把带 alpha 的 PNG 合成到纯色底上（线性 → 直接写回 sRGB 图）。

    Blender 里的 pixels 是 float 线性值，写 PNG 时按 sRGB 编码；这里只做 alpha 混合，
    不碰色彩变换，所以 fill 要按**线性**给（0.16 ≈ #6b6b6b 的 sRGB 观感偏深）。
    """
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    a = buf.reshape(-1, 4)
    alpha = a[:, 3:4]
    a[:, :3] = a[:, :3] * alpha + float(fill) * (1.0 - alpha)
    a[:, 3] = 1.0
    img.pixels.foreach_set(a.reshape(-1))
    img.filepath_raw = path
    img.file_format = "PNG"
    img.save()


def stretch_cmap(t):
    """拉伸比 → RGBA 色带（蓝=1.0 不动，黄≈2.0，红≥3.5）。纯 numpy，单测钉边界。

    放在单源里（ADR §二十.39）：判词、出图、矩阵若各自调色，同一读数会看起来不一样。
    """
    import numpy as np
    t = np.clip((np.asarray(t, dtype=float) - 1.0) / 2.5, 0.0, 1.0)
    r = np.clip((t - 0.55) / 0.45, 0.0, 1.0)
    g = np.clip(1.0 - np.abs(t - 0.55) / 0.30, 0.0, 1.0) * 0.85
    b = np.clip(1.0 - t / 0.55, 0.0, 1.0)
    return np.stack([r, g, b, np.ones_like(r)], axis=-1)


def setup_mat_workbench(scene, size_x=800, size_y=800):
    """材质/顶点色 Workbench 口径（消费者：riglib.setup_ortho_camera → limb_probe 等）。

    MATERIAL 色模式 + 无腔体 + **透明底**：limb_probe 那批老图实测 alpha=0、RGB 底 0/0/0
    （贴在白底查看器上就是白底灰模）。透明是**既有观感**，不是靠 headless 默认的运气——
    显式写 `film_transparent=True` + 黑 VIEWPORT 底，产物逐像素与老图对齐。
    """
    setup_gray_workbench(scene, size_x, size_y, color_type="MATERIAL",
                         background=(0.0, 0.0, 0.0), cavity=False, aa=None)
    scene.render.film_transparent = True


def setup_section_workbench(scene, size_x=560, size_y=560):
    """切面（横切俯拍）口径：OBJECT 色模式 + 浅灰底 0.97 + 无腔体 + 默认 AA。

    为什么和灰模不同底：切面图是同件**前后对照**看尖刺/翻折，浅底能把黑边尖刺看清楚；
    暗底那套（0.13）是全身剪影用。两者同一条 `setup_gray_workbench`，只是参数分支。
    """
    setup_gray_workbench(scene, size_x, size_y, color_type="OBJECT",
                         background=(0.97, 0.97, 0.97), cavity=False, aa=None)


def create_ortho_cam(scene, name="cam", reuse=False):
    """创建正交相机并设为活动相机，返回 (cam, cam_data)。

    `reuse=True`：同名相机已存在就复用（切面图每格重渲都新建一个 SECTION_CAM，
    几十格后场景里堆一堆残留相机，出 .blend 时一起被带走）。
    """
    if reuse:
        ob = bpy.data.objects.get(name)
        if ob is not None and ob.type == "CAMERA":
            scene.camera = ob
            return ob, ob.data
    cam_data = bpy.data.cameras.new(name)
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new(name, cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam, cam_data


def render_to(scene, path=None, guard=None, min_fill=0.02):
    """唯一出图出口：render.render(write_still) + 出图后守门（空图/裁边）。

    guard 默认 = 非透明背景且未设 SKIP_SHOT_GUARD=1。
    **特写、局部放大这类「故意裁边」的图必须显式 guard=False**，否则会被误拦——
    这不是 bug，是设计：默认图是要交付的整身构图。
    """
    import bpy
    import os
    if path is not None:
        scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    out = bpy.path.abspath(scene.render.filepath)
    if guard is None:
        guard = (not scene.render.film_transparent) and os.environ.get("SKIP_SHOT_GUARD", "") != "1"
    if guard:
        from diagnostics.probes.img_probe import assert_framed           # 纯 numpy 判据（底层模块，不碰 bpy）
        assert_framed(_read_rgba(out), min_fill=min_fill)
    return out


def _read_rgba(path):
    """读回刚渲染的 PNG（float32 HxWx4，自上而下）。bpy 读图留在本层：
    img_probe 只做纯判据，读像素由调用方提供，这样它才能在系统 python 里单测。"""
    img = bpy.data.images.load(os.path.abspath(path), check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    bpy.data.images.remove(img)
    return buf.reshape(h, w, 4)[::-1]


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
