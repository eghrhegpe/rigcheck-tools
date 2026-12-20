# -*- coding: utf-8 -*-
"""uv_shot.py — UV 变体的可复现出图（棋盘对照 / 面积畸变热图）

为什么要有它：ADR 二十.118 那几张「head 四版对照」的图此前是 /tmp 里的一次性脚本画的，
/tmp 一清就复现不了。这里把两件事收成共享脚本：

  1) 棋盘：把 UV 直接当棋盘坐标渲染（棋盘密度 ≈ 纹理密度），用来读「有没有切缝线、
     方格有没有被拉歪」。走 Blender，正交相机自动按 bbox 取景。
  2) 畸变热图：逐面面积畸变（UV 面积占比 ÷ 3D 面积占比，对称取 max(r, 1/r)），
     正面投影 + 由远到近排序，纯 matplotlib，不开 Blender。

用法：
  python3 _rigcheck/uv_shot.py checker --obj base.obj --obj hc.obj \\
      --label "基线 4 片/缝 574mm" --label "hc 3 片/缝 0mm" --out pair.png
  python3 _rigcheck/uv_shot.py heat --obj base.obj --obj hc.obj --out heat.png

单位：OBJ 顶点最大绝对值 < 10 视为「米」，出图前统一乘 1000 转毫米；否则按毫米。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402
from core.blender_path import blender_argv  # noqa: E402
from paths_hash import REPO_ROOT  # noqa: E402  仓库根唯一事实源


import argparse
import os
import shutil
import subprocess
import sys
import tempfile

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

import uv_swap_core as C  # noqa: E402
import uv_params as _uv_params  # noqa: E402
from proc_io import write_json  # noqa: E402

# ---------------------------------------------------------------- 纯函数（可单测）
def face_dist(P, F, UV, UVp):
    """逐面面积畸变——**口径唯一走 uv_seam_metrics.measure**（片内按中位归一）。

    返回 (dist_per_face, 读数 dict)。d = max(r, 1/r)，拉大 2 倍和压小 2 倍都读 2.0。
    这里不另立一套归一法：二十.118 里报的 p50 1.043 / p95 1.258 就是这套口径，
    出图必须和文档同源，否则同一件会出现两个 p95。
    """
    import uv_seam_metrics as M
    res, root, dist = M.measure(P, F, UVp, UV)
    d = np.asarray(dist, float)
    rec = dict(faces=int(len(d)),
               p50=round(float(np.percentile(d, 50)), 3),
               p95=round(float(np.percentile(d, 95)), 3),
               p99=round(float(np.percentile(d, 99)), 3),
               max=round(float(d.max()), 3),
               gt2=int((d > 2).sum()),
               gt4=int((d > 4).sum()))
    return d, rec


def load(obj):
    """读 OBJ，返回 (V, VT, F, 单位倍数)；F 形如 (nf, 2, 3)，第 0 行顶点、第 1 行 vt（1-based）。"""
    V, VT, F = C.read_obj(obj)
    V = np.asarray(V, float)
    VT = np.asarray(VT, float)
    F = np.asarray(F, int)
    scale = 1000.0 if np.abs(V).max() < 10 else 1.0
    return V * scale, VT, F, scale


def load_for_measure(obj):
    """读成 uv_seam_metrics 要的 (P, F, UVp, UV, unit)：F 是 0-based 三角表。"""
    import uv_seam_metrics as M
    V, F, UV, UVp = M.load_obj(obj)
    unit = 1000.0 if np.abs(V).max() < 10 else 1.0
    return V * unit, F, UV, UVp, unit


def parse_crop(text):
    """--crop "x0:x1,y0:y1"（毫米）→ ((x0,x1),(y0,y1))；None 表示按 bbox 自动取景。"""
    if not text:
        return None
    parts = str(text).split(",")
    if len(parts) != 2:
        raise ValueError('--crop 要写成 "x0:x1,y0:y1"（毫米）')
    box = []
    for clause in parts:
        lo, _, hi = clause.partition(":")
        box.append((float(lo), float(hi)))
    return box[0], box[1]


def front_box(V, pad=1.12):
    """正面取景框：**OBJ 是 Y-up（高度在 y、进深在 z）**，正面看的是 x-y 平面。

    返回 ((x0, x1), (y0, y1))。二十.118 旧版把 x-z 当正面，实际画的是俯视 —— 已修正。
    """
    x0, x1 = float(V[:, 0].min()), float(V[:, 0].max())
    y0, y1 = float(V[:, 1].min()), float(V[:, 1].max())
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    half = max(x1 - x0, y1 - y0) / 2.0 * pad
    return (cx - half, cx + half), (cy - half, cy + half)


# ---------------------------------------------------------------- 棋盘（Blender）
# 记牢坐标系：OBJ 是 Y-up（x 右、y 高、z 进深），Blender 导入后是 (x, -z, y)。
# 所以相机中心要按 Blender 空间传：bx = x 中位，by = -z 中位，bz = y 中位。
_BLENDER_SCRIPT = r'''
import bpy, sys, math
src, dst, res, ortho, bx, by, bz, axis = sys.argv[-8:]
res, ortho = int(res), float(ortho)
bx, by, bz = float(bx), float(by), float(bz)
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=src)
ob = [o for o in bpy.context.scene.objects if o.type == 'MESH'][0]
mat = bpy.data.materials.new("chk"); mat.use_nodes = True
nt = mat.node_tree; nt.nodes.clear()
out = nt.nodes.new("ShaderNodeOutputMaterial"); em = nt.nodes.new("ShaderNodeEmission")
tex = nt.nodes.new("ShaderNodeTexChecker"); tex.inputs["Scale"].default_value = 28.0
uv = nt.nodes.new("ShaderNodeTexCoord")
nt.links.new(uv.outputs["UV"], tex.inputs["Vector"])
nt.links.new(tex.outputs["Color"], em.inputs["Color"])
nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
ob.data.materials.clear(); ob.data.materials.append(mat)
cam_d = bpy.data.cameras.new("c"); cam_d.type = 'ORTHO'; cam_d.ortho_scale = ortho
cam = bpy.data.objects.new("c", cam_d); bpy.context.scene.collection.objects.link(cam)
if axis == 'front':
    cam.location = (bx, by - 1.0, bz); cam.rotation_euler = (math.pi / 2, 0, 0)
elif axis == 'back':
    cam.location = (bx, by + 1.0, bz); cam.rotation_euler = (math.pi / 2, 0, math.pi)
else:
    cam.location = (bx + 1.0, by, bz); cam.rotation_euler = (math.pi / 2, 0, math.pi / 2)
bpy.context.scene.camera = cam
sc = bpy.context.scene
sc.render.engine = 'CYCLES'; sc.cycles.samples = 8; sc.cycles.device = 'CPU'
sc.render.resolution_x = res; sc.render.resolution_y = res
sc.render.film_transparent = True
sc.render.filepath = dst
bpy.ops.render.render(write_still=True)
print("UVSHOT", dst)
'''


_RENDER_CHECKER_DEFAULTS = {
    "res": 700, "view": "front", "blender": None, "margin": 1.12, "crop": None,
}
_RENDER_CHECKER_LEGACY_KEYS = ("res", "view", "blender", "margin", "crop")
normalize_render_checker_params = _uv_params.make_param_normalizer(
    _RENDER_CHECKER_DEFAULTS, "render_checker")


def render_checker(obj, out, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _RENDER_CHECKER_LEGACY_KEYS]
    if bad:
        raise TypeError("render_checker() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_RENDER_CHECKER_LEGACY_KEYS):
        raise TypeError("render_checker() takes from 2 to 7 positional arguments but %d were given"
                        % (len(legacy) + 2))
    cfg = _uv_params.bind_legacy_options(
        normalize_render_checker_params, _RENDER_CHECKER_LEGACY_KEYS, legacy, options,
        "render_checker")
    res, view, blender = cfg["res"], cfg["view"], cfg["blender"]
    margin, crop = cfg["margin"], cfg["crop"]
    """渲染「UV 当棋盘」的一张图。返回输出路径；Blender 缺失时抛 RuntimeError。"""
    V, VT, F, unit = load(obj)
    xr, yr = crop or front_box(V, margin)
    bx = (xr[0] + xr[1]) / 2.0 / unit
    bz = (yr[0] + yr[1]) / 2.0 / unit
    by = -float(V[:, 2].mean()) / unit
    ortho = max(xr[1] - xr[0], yr[1] - yr[0]) / unit
    b = blender or find_blender()
    if not b:
        raise RuntimeError("找不到 Blender（--blender 指一个可执行文件）")
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as fh:
        fh.write(_BLENDER_SCRIPT)
        script = fh.name
    cmd = blender_argv(b, script, os.path.abspath(obj), os.path.abspath(out), str(int(res)), "%.6f" % ortho, "%.6f" % bx, "%.6f" % by, "%.6f" % bz, view, exit_code=None, python_flag='--python')
    r = run_capture(cmd)
    os.unlink(script)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("Blender 渲染失败：%s" % (r.stderr.strip()[-400:] or r.stdout[-400:]))
    return out


def find_blender():
    """按仓库约定找 Blender：环境变量 → /home/user/dev/_tools 下的解包目录 → PATH。"""
    env = os.environ.get("BLENDER") or os.environ.get("RIGCHECK_BLENDER")
    if env and os.path.exists(env):
        return env
    root = str(REPO_ROOT.parent / "_tools")
    if os.path.isdir(root):
        for name in sorted(os.listdir(root)):
            if name.startswith("blender-"):
                cand = os.path.join(root, name, "blender")
                if os.path.exists(cand):
                    return cand
    for p in os.environ.get("PATH", "").split(os.pathsep):
        cand = os.path.join(p, "blender")
        if os.path.exists(cand):
            return cand
    return None



_TEX_SCRIPT = r'''
import bpy, sys, math, os
src, dst, res, view, objname, tex, zoom = sys.argv[-7:]
res = int(res); zoom = float(zoom)
bpy.ops.wm.open_mainfile(filepath=src)
ob = bpy.data.objects[objname]
for o in bpy.data.objects:            # 只留目标件：否则别的件挡在前面、还全是黑材质
    if o.type == 'MESH' and o is not ob:
        o.hide_render = True
print("BBOX", objname, tuple(round(v, 3) for v in ob.dimensions))
# bbox（世界坐标）→ 正交取景：正面看 x-y（OBJ/Blender 这里都按 Blender 的 x-z 归一到相机平面）
pts = [ob.matrix_world @ v.co for v in ob.data.vertices]
xs = [p.x for p in pts]; ys = [p.y for p in pts]; zs = [p.z for p in pts]
cx, cy, cz = (min(xs)+max(xs))/2, (min(ys)+max(ys))/2, (min(zs)+max(zs))/2
if view == 'front':
    cam_loc, cam_rot, half = (cx, cy-2.0, cz), (math.pi/2, 0, 0), max(max(xs)-min(xs), max(zs)-min(zs))/2
elif view == 'back':
    cam_loc, cam_rot, half = (cx, cy+2.0, cz), (math.pi/2, 0, math.pi), max(max(xs)-min(xs), max(zs)-min(zs))/2
else:
    cam_loc, cam_rot, half = (cx+2.0, cy, cz), (math.pi/2, 0, math.pi/2), max(max(ys)-min(ys), max(zs)-min(zs))/2
cam_d = bpy.data.cameras.new("c"); cam_d.type='ORTHO'; cam_d.ortho_scale = half*2*1.08/zoom
cam = bpy.data.objects.new("c", cam_d); bpy.context.scene.collection.objects.link(cam)
cam.location = cam_loc; cam.rotation_euler = cam_rot
bpy.context.scene.camera = cam
# 只给这个物体换材质：底色当自发光，读纹素密度/拉伸最直观
img = bpy.data.images.load(tex)
mat = bpy.data.materials.new("uvtex"); mat.use_nodes = True
nt = mat.node_tree; nt.nodes.clear()
out = nt.nodes.new("ShaderNodeOutputMaterial"); em = nt.nodes.new("ShaderNodeEmission")
tx = nt.nodes.new("ShaderNodeTexImage"); tx.image = img; tx.interpolation = 'Closest'
nt.links.new(tx.outputs["Color"], em.inputs["Color"])
nt.links.new(em.outputs["Emission"], out.inputs["Surface"])
ob.data.materials.clear(); ob.data.materials.append(mat)
sc = bpy.context.scene
sc.render.engine='CYCLES'; sc.cycles.samples=8; sc.cycles.device='CPU'
sc.render.resolution_x=res; sc.render.resolution_y=res; sc.render.film_transparent=True
sc.render.filepath=dst
bpy.ops.render.render(write_still=True)
print("UVSHOT", dst)
'''


_RENDER_TEXTURED_DEFAULTS = {"res": 800, "view": "front", "blender": None, "zoom": 1.0}
_RENDER_TEXTURED_LEGACY_KEYS = ("res", "view", "blender", "zoom")
normalize_render_textured_params = _uv_params.make_param_normalizer(
    _RENDER_TEXTURED_DEFAULTS, "render_textured")


def render_textured(blend, objname, tex, out, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _RENDER_TEXTURED_LEGACY_KEYS]
    if bad:
        raise TypeError("render_textured() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_RENDER_TEXTURED_LEGACY_KEYS):
        raise TypeError("render_textured() takes from 4 to 8 positional arguments but %d were given"
                        % (len(legacy) + 4))
    cfg = _uv_params.bind_legacy_options(
        normalize_render_textured_params, _RENDER_TEXTURED_LEGACY_KEYS, legacy, options,
        "render_textured")
    res, view, blender, zoom = cfg["res"], cfg["view"], cfg["blender"], cfg["zoom"]
    """用真实贴图渲一张（材质临时换成该贴图自发光，看纹素密度/拉伸）。"""
    b = blender or find_blender()
    if not b:
        raise RuntimeError("找不到 Blender（--blender 指一个可执行文件）")
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as fh:
        fh.write(_TEX_SCRIPT)
        script = fh.name
    cmd = blender_argv(b, script, os.path.abspath(blend), os.path.abspath(out), str(int(res)), view, objname, os.path.abspath(tex), "%.3f" % float(zoom), exit_code=None, python_flag='--python')
    r = run_capture(cmd)
    os.unlink(script)
    if r.returncode != 0 or not os.path.exists(out):
        raise RuntimeError("Blender 渲染失败：%s" % (r.stderr.strip()[-400:] or r.stdout[-400:]))
    return out


# ---------------------------------------------------------------- 畸变热图（matplotlib）
_DRAW_HEAT_DEFAULTS = {
    "labels": None, "view": "front", "vmax": 3.7, "dpi": 140, "crop": None,
}
_DRAW_HEAT_LEGACY_KEYS = ("labels", "view", "vmax", "dpi", "crop")
normalize_draw_heat_params = _uv_params.make_param_normalizer(_DRAW_HEAT_DEFAULTS, "draw_heat")


def draw_heat(objs, out, *legacy, **options):
    bad = [key for key in options if key != "params" and key not in _DRAW_HEAT_LEGACY_KEYS]
    if bad:
        raise TypeError("draw_heat() got an unexpected keyword argument '%s'" % bad[0])
    if len(legacy) > len(_DRAW_HEAT_LEGACY_KEYS):
        raise TypeError("draw_heat() takes from 2 to 7 positional arguments but %d were given"
                        % (len(legacy) + 2))
    cfg = _uv_params.bind_legacy_options(
        normalize_draw_heat_params, _DRAW_HEAT_LEGACY_KEYS, legacy, options, "draw_heat")
    labels, view, vmax = cfg["labels"], cfg["view"], cfg["vmax"]
    dpi, crop = cfg["dpi"], cfg["crop"]
    """把若干 OBJ 的面积畸变按面涂色、正面投影并排画出来（由远到近排序保证遮挡正确）。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import colors as mcolors
    from matplotlib.collections import PolyCollection

    labels = labels or [os.path.basename(o) for o in objs]
    vm = max(1.01, float(vmax))
    norm = mcolors.Normalize(0, np.log2(vm))
    cmap = plt.get_cmap("inferno")
    n = len(objs)
    fig, axs = plt.subplots(1, n, figsize=(5.1 * n, 5.2), facecolor="w", squeeze=False)
    boxes = []
    data = []
    for o in objs:
        V, VT, F, unit = load(o)
        P, F0, UV, UVp, _u = load_for_measure(o)
        d, _rec = face_dist(P, F0, UV, UVp)
        data.append((V, F, d))
        boxes.append(crop or front_box(V, 1.04))
    x0 = min(b[0][0] for b in boxes)
    x1 = max(b[0][1] for b in boxes)
    z0 = min(b[1][0] for b in boxes)
    z1 = max(b[1][1] for b in boxes)
    for ax, (V, F, d), lab in zip(axs[0], data, labels):
        Fv = F[:, 0, :] - 1
        tri = V[Fv][:, :, [0, 1]]
        depth = V[Fv][:, :, 2].mean(1)      # y-up 件：z 是进深，正面看越靠前（z 越大）越晚画
        order = np.argsort(depth)
        ax.add_collection(PolyCollection(tri[order],
                                         facecolors=cmap(norm(np.log2(d[order]))),
                                         edgecolors="none"))
        ax.set_xlim(x0, x1)
        ax.set_ylim(z0, z1)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(lab, fontsize=9.5)
    sm = plt.cm.ScalarMappable(norm=norm, cmap=cmap)
    cb = fig.colorbar(sm, ax=axs.ravel().tolist(), fraction=0.028, pad=0.03)
    cb.set_label("面积畸变（%.1f 倍封顶）" % vm, fontsize=8, labelpad=10)
    fig.savefig(out, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    return out


def stitch(pngs, out, titles=None, suptitle=None, dpi=130):
    """把若干张 PNG 横向拼成一张对照图（棋盘对照用）。"""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import matplotlib.image as mpimg

    n = len(pngs)
    fig, axs = plt.subplots(1, n, figsize=(5.1 * n, 5.2), facecolor="w", squeeze=False)
    for ax, p, t in zip(axs[0], pngs, titles or [os.path.basename(p) for p in pngs]):
        ax.imshow(mpimg.imread(p))
        ax.axis("off")
        ax.set_title(t, fontsize=9.5)
    if suptitle:
        fig.suptitle(suptitle, fontsize=10.5)
    fig.tight_layout()
    fig.savefig(out, dpi=dpi, bbox_inches="tight")
    plt.close(fig)
    return out


# ---------------------------------------------------------------- CLI
def _run_checker(a):
    if a.cmd == "checker":
        if len(a.obj) == 1:
            render_checker(a.obj[0], a.out, res=a.res, view=a.view, blender=a.blender,
                           crop=parse_crop(a.crop))
            print("UVSHOT %s" % a.out)
            return 0
        # 多张：各自渲到临时文件（--keep 时落到 <out>_1/_2…），再拼成一张
        tmpdir = tempfile.mkdtemp(prefix="uvshot_")
        parts = []
        for i, o in enumerate(a.obj):
            p = (a.out.replace(".png", "_%d.png" % (i + 1)) if a.keep
                 else os.path.join(tmpdir, "p%d.png" % (i + 1)))
            render_checker(o, p, res=a.res, view=a.view, blender=a.blender,
                           crop=parse_crop(a.crop))
            parts.append(p)
        stitch(parts, a.out, titles=a.label)
        if not a.keep:
            for p in parts:
                os.unlink(p)
            os.rmdir(tmpdir)
        print("UVSHOT %s" % a.out)
        return 0


def _run_tex(a):
    if a.cmd == "tex":
        tmpdir = tempfile.mkdtemp(prefix="uvshot_tex_")
        parts, titles = [], []
        for i, item in enumerate(a.item):
            bits = item.split(":")
            blend, objname, tex = bits[0], bits[1], bits[2]
            label = ":".join(bits[3:]) if len(bits) > 3 else os.path.basename(blend)
            p = os.path.join(tmpdir, "t%d.png" % (i + 1))
            render_textured(blend, objname, tex, p, res=a.res, view=a.view, blender=a.blender,
                            zoom=a.zoom)
            parts.append(p); titles.append(label)
        if len(parts) == 1:
            shutil.move(parts[0], a.out)
        else:
            stitch(parts, a.out, titles=titles)
        print("UVSHOT %s" % a.out)
        return 0


def _run_heat(a):
    draw_heat(a.obj, a.out, labels=a.label, vmax=a.vmax, crop=parse_crop(a.crop))
    if a.json:
        import json
        rec = []
        for o in a.obj:
            P, F0, UV, UVp, _u = load_for_measure(o)
            _d, rr = face_dist(P, F0, UV, UVp)
            rr["obj"] = os.path.basename(o)
            rec.append(rr)
        write_json(a.json, rec, indent=2)
        print("UVSHOT json %s" % a.json)
    print("UVSHOT %s" % a.out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="UV 变体出图：棋盘（Blender）/ 面积畸变热图（matplotlib）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    ck = sub.add_parser("checker", help="UV 当棋盘渲染；多个 --obj 自动拼成对照图")
    ck.add_argument("--obj", action="append", required=True, help="OBJ 路径，可重复")
    ck.add_argument("--label", action="append", default=None, help="与 --obj 一一对应的标题")
    ck.add_argument("--out", required=True, help="输出 PNG（多张时拼成一张）")
    ck.add_argument("--res", type=int, default=700)
    ck.add_argument("--view", default="front", choices=["front", "back", "side"])
    ck.add_argument("--blender", default=None)
    ck.add_argument("--crop", default=None, help='取景框覆盖 "x0:x1,y0:y1"（毫米），默认按 bbox')
    ck.add_argument("--keep", action="store_true", help="保留单张（输出名加 _1/_2 后缀）")

    ht = sub.add_parser("heat", help="逐面面积畸变热图（正面投影）")
    ht.add_argument("--obj", action="append", required=True)
    ht.add_argument("--label", action="append", default=None)
    ht.add_argument("--out", required=True)
    ht.add_argument("--vmax", type=float, default=3.7, help="色标上限（倍数），默认 3.7")
    ht.add_argument("--json", default=None, help="顺带存逐面畸变分位读数")
    ht.add_argument("--crop", default=None, help='取景框覆盖 "x0:x1,y0:y1"（毫米）')

    tx = sub.add_parser("tex", help="用真实贴图渲一张（材质临时换成自发光），多个 --item 拼成对照图")
    tx.add_argument("--item", action="append", required=True,
                    help='"blend:object:tex:label"，可重复；label 可省（用文件名）')
    tx.add_argument("--out", required=True)
    tx.add_argument("--res", type=int, default=800)
    tx.add_argument("--view", default="front", choices=["front", "back", "side"])
    tx.add_argument("--zoom", type=float, default=1.0, help="帧内放大倍数（1 = 按 bbox 取景）")
    tx.add_argument("--blender", default=None)

    a = ap.parse_args(argv)
    if a.cmd == "checker":
        return _run_checker(a)
    if a.cmd == "tex":
        return _run_tex(a)
    return _run_heat(a)



if __name__ == "__main__":
    sys.exit(main())
