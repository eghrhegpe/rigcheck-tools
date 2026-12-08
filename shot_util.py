# -*- coding: utf-8 -*-
"""shot_util.py — 资产出图取景的唯一实现：世界包围盒 + 正交相机 + 五向对准。

为什么要有（docs/1163 §6）：同一个月里踩了两次同一个坑——
  独角兽内衬球用局部 loc/scale 算位置 → 渲染时向后穿出 2cm；
  芳乃合并体用 me.vertices 局部坐标算 bbox → 相机对着空气出图为空。
两次的根因都是「把对象局部坐标当成世界坐标」。

本文件把三件事固化成函数，纯 numpy 部分可脱离 Blender 单测：
  1. bake_world(obj)     把 matrix_world 烘进网格并重置，之后顶点就是世界坐标；
  2. world_bounds(obj)   烘完再取 bbox，绝不直接信 me.vertices；
  3. look_at(loc, target) 相机朝 -Z / up +Y 的欧拉角，纯数学，给 (rx, ry, rz) 度。

用法（Blender 内）：
    from shot_util import bake_world, world_bounds, ortho_setup, shot
    bake_world(obj)
    lo, hi = world_bounds(obj)
    cam = ortho_setup(scene, lo, hi)          # 自动 ortho_scale = 身高 * 1.06
    shot(scene, cam, lo, hi, 'front', '/tmp/a.png')
"""
from __future__ import annotations

import math


def _has_bpy():
    try:
        import bpy  # noqa: F401
        return True
    except Exception:
        return False


def coverage(arr, bg=None, tol=0.06, stride=2):
    """前景覆盖率。bg=None 时自动取「画面外圈中位色」——不依赖色彩管理，色管改了也不会误判。"""
    np = _np()
    a = np.asarray(arr, dtype=float)
    if a.ndim != 3:
        raise ValueError("需要 HxWxC 数组")
    a3 = a[:, :, :3]
    if bg is None:
        edge = np.concatenate([a3[0], a3[-1], a3[:, 0], a3[:, -1]])
        bg = np.median(edge, axis=0)
    a = a3[::stride, ::stride, :]
    b = np.asarray(bg, dtype=float)[:3]
    return float((np.abs(a - b).max(axis=2) > tol).mean())


def foreground_mask(arr, bg=None, tol=0.06):
    """与背景差异超过 tol 的前景像素布尔图（HxW）。"""
    np = _np()
    a = np.asarray(arr, dtype=float)
    if a.ndim != 3:
        raise ValueError("需要 HxWxC 数组")
    a3 = a[:, :, :3]
    if bg is None:
        edge = np.concatenate([a3[0], a3[-1], a3[:, 0], a3[:, -1]])
        bg = np.median(edge, axis=0)
    return np.abs(a3 - np.asarray(bg, dtype=float)[:3]).max(axis=2) > tol


def framed(arr, bg=None, tol=0.06, margin_px=2):
    """主体外接框 + 是否触及画面边。touch 非空 = 疑似被裁边。"""
    np = _np()
    m = foreground_mask(arr, bg=bg, tol=tol)
    if not m.any():
        return {"empty": True, "touch": ["all"], "fill": 0.0}
    ys, xs = np.where(m)
    h, w = m.shape
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    touch = []
    if x0 <= margin_px: touch.append("left")
    if x1 >= w - 1 - margin_px: touch.append("right")
    if y0 <= margin_px: touch.append("top")
    if y1 >= h - 1 - margin_px: touch.append("bottom")
    return {"empty": False, "x0": x0, "x1": x1, "y0": y0, "y1": y1,
            "w": w, "h": h, "touch": touch, "fill": float(m.mean()),
            "cover_w": (x1 - x0 + 1) / w, "cover_h": (y1 - y0 + 1) / h}


def assert_framed(arr, bg=None, tol=0.06, margin_px=2, min_fill=0.02):
    """两件事一起守：不是空图、主体没被裁边。"""
    f = framed(arr, bg=bg, tol=tol, margin_px=margin_px)
    if f["empty"] or f["fill"] < min_fill:
        raise AssertionError("疑似空图：前景覆盖 %.3f%% < %.1f%%" % (f["fill"] * 100, min_fill * 100))
    if f["touch"]:
        raise AssertionError(
            "疑似裁边：主体触及 %s 边｜外接框 x %d..%d / %d, y %d..%d / %d"
            % ("/".join(f["touch"]), f["x0"], f["x1"], f["w"], f["y0"], f["y1"], f["h"]))
    return f


def blank_cover(arr):
    """自适应「有没有东西」：透明图看 alpha 覆盖，实底图看与背景差。只回答空不空。"""
    np = _np()
    a = np.asarray(arr, dtype=float)
    if a.ndim != 3 or a.shape[2] < 4:
        return coverage(a)
    alpha = a[:, :, 3]
    if (alpha > 0.01).mean() < 0.985:          # 明显有透明区域 → 用 alpha 判
        return float((alpha > 0.05).mean())
    return coverage(a)


def assert_sequence_samples(paths, min_cover=0.005, reader=None):
    """序列抽帧守门：只判「有没有东西」，不判构图（绕圈/摆姿贴边是合法的）。

    返回每帧覆盖列表；任一帧 < min_cover → 抛错并指出是哪一帧。
    """
    if not paths:
        raise AssertionError("序列抽帧为空")
    rd = reader or read_png
    covers = []
    for p in paths:
        c = blank_cover(rd(p))
        covers.append((p, c))
        if c < min_cover:
            raise AssertionError("序列帧疑似空白：%s 覆盖 %.3f%% < %.2f%%"
                                 % (p, c * 100, min_cover * 100))
    return covers


def assert_not_blank(arr, bg=None, min_cover=0.02, tol=0.06):
    """出图必须不是空的：前景覆盖低于 min_cover 直接抛错。

    为什么加（docs/1164）：1163 那次相机对空出图，账上一切正常、图是纯背景，
    靠人眼才发现。基线对比（shot_base）要有人先 accept 才有基线，第一次出图拦不住。
    """
    c = coverage(arr, bg, tol=tol)
    if c < min_cover:
        raise AssertionError(f"疑似空图：前景覆盖 {c:.3%} < {min_cover:.1%}")
    return c


def read_png(path):
    """Blender 内读 PNG 为 float32 HxWx4（唯一实现走 bpy，Blender 无 PIL）。"""
    import bpy
    np = _np()
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    bpy.data.images.remove(img)   # 不删会在 bpy.data 里堆 .001/.002 副本，批量守门时膨胀
    return buf.reshape(h, w, 4)[::-1]   # Blender 自下而上 → 翻成自上而下


def _np():
    import numpy as np
    return np


def bake_world(obj):
    """把对象变换烘进网格（顶点变世界坐标），并重置对象矩阵。返回 obj。"""
    obj.data.transform(obj.matrix_world)
    obj.data.update()
    obj.matrix_world.identity()
    return obj


def world_bounds(obj):
    """返回世界空间 (min, max)：先保证矩阵已烘入网格，不信 me.vertices 的局部坐标。"""
    np = _np()
    co = np.array([v.co[:] for v in obj.data.vertices], dtype=float)
    if not co.size:
        raise ValueError("对象没有顶点")
    return co.min(0).tolist(), co.max(0).tolist()


def height_axis(lo, hi):
    """站立体取最长轴（身高）；返回 0/1/2。"""
    np = _np()
    ext = (np.array(hi) - np.array(lo))
    return int(np.argmax(ext))


def ortho_scale(lo, hi, margin=1.06, aspect=None, axis=2):
    """正交取景的**竖向跨度**（ortho_scale），公式委托 `shotlib.frame_span`（唯一实现）。

    口径来源：shotlib 坑 6（2026-07-07 实测）——竖幅里按「宽度 × aspect」算会裁宽，
    宽件必须 **除** aspect：`span = margin * max(竖向, 横向/aspect)`。
    1165 实测：宽 1.4 / 高 1.0 / aspect 0.8 时，旧「最长轴 × margin」只给 1.484，
    横向可见 1.187 < 1.4，裁 15%。

    axis：高度轴，默认 2（Blender 世界 z）。**横躺资产（转台/躺姿）请显式传 axis=0/1**，
          否则会拿长度当身高，整身图挤成一条。
    aspect：画幅宽高比 = resolution_x / resolution_y；None 视为 1.0（方形）。
    """
    from shotlib import frame_span
    h = hi[axis] - lo[axis]
    others = [i for i in range(3) if i != axis]
    w = max(hi[others[0]] - lo[others[0]], hi[others[1]] - lo[others[1]])
    asp = 1.0 if not aspect else float(aspect)
    return float(frame_span(w, h, asp, mult=float(margin)))


def center_of(lo, hi, at=None):
    """包围盒中心；at 可指定某一轴取固定高度（如头部特写传 z=0.86）。"""
    c = [(lo[i] + hi[i]) / 2.0 for i in range(3)]
    if at:
        for i, v in at.items():
            c[int(i)] = float(v)
    return c


def look_at(loc, target, up=(0, 0, 1)):
    """相机在 loc 看向 target 时应设的欧拉角（度）。Blender 相机朝 -Z、up +Y。

    纯数学实现，不需要 mathutils，因此可脱离 Blender 单测。
    """
    np = _np()
    L = np.array(loc, float)
    T = np.array(target, float)
    d = T - L
    n = np.linalg.norm(d)
    if n < 1e-9:
        raise ValueError("相机与目标重合")
    z = -d / n
    u = np.array(up, float)
    x = np.cross(u, z)
    if np.linalg.norm(x) < 1e-8:          # 视线与 up 平行，换一个 up
        u = np.array([0, 1, 0.0])
        x = np.cross(u, z)
    x = x / np.linalg.norm(x)
    y = np.cross(z, x)
    R = np.stack([x, y, z], axis=1)       # 列 = 相机三轴的世界表示
    sy = math.hypot(R[0, 0], R[1, 0])
    rx = math.atan2(R[2, 1], R[2, 2])
    ry = math.atan2(-R[2, 0], sy if sy > 1e-12 else 1e-12)
    rz = math.atan2(R[1, 0], R[0, 0])
    return (math.degrees(rx), math.degrees(ry), math.degrees(rz))


def views(lo, hi, radius=None, at=None):
    """五向取景表：front / back / left / right / q34。方向沿「深度」轴两侧与「宽度」轴两侧。

    Blender 里 front 指对着模型正面的相机位置，具体朝哪由 radius 的正负决定，
    调用方可以按需交换 front/back（本函数给的是 +depth 侧为 front）。
    """
    h = height_axis(lo, hi)
    depth = [i for i in range(3) if i != h][0]
    width = [i for i in range(3) if i not in (h, depth)][0]
    c = center_of(lo, hi, at)
    span = max(hi[i] - lo[i] for i in range(3))
    R = float(radius or span * 2.0)
    out = []
    for name, sign_d, sign_w in (("front", 1, 0), ("back", -1, 0),
                                 ("left", 0, -1), ("right", 0, 1),
                                 ("q34", 0.72, 0.72)):
        loc = list(c)
        loc[depth] += R * sign_d
        loc[width] += R * sign_w
        out.append((name, loc, c))
    return out


def ortho_setup(scene, lo, hi, name="C", margin=1.06, at=None):
    """正交相机：相机创建复用 render_common.create_ortho_cam（唯一实现），本函数只补 ortho_scale。

    不自己 new 相机——render_common 是渲染口径单源，这里再造一份就是第五套分叉（docs/1164）。
    """
    from render_common import create_ortho_cam
    import bpy
    obj = bpy.data.objects.get(name)
    if obj is not None and obj.type == "CAMERA":
        cam_data = obj.data
        scene.camera = obj
    else:
        obj, cam_data = create_ortho_cam(scene, name)
    cam_data.type = "ORTHO"
    asp = float(scene.render.resolution_x) / float(scene.render.resolution_y or 1)
    cam_data.ortho_scale = ortho_scale(lo, hi, margin, aspect=asp)
    return obj


def shot(scene, cam_obj, lo, hi, kind, filepath, radius=None, at=None):
    """按五向表取一向出图。返回写出的路径。"""
    table = {n: (loc, c) for n, loc, c in views(lo, hi, radius, at)}
    if kind not in table:
        raise KeyError(f"未知视角 {kind}，可选 {list(table)}")
    loc, c = table[kind]
    cam_obj.location = loc
    cam_obj.rotation_euler = [math.radians(a) for a in look_at(loc, c)]
    scene.render.filepath = filepath
    import bpy
    bpy.ops.render.render(write_still=True)
    return filepath
