# AI生成
"""diagnostics/probes/img_probe.py — 出图判读的图像原语（**纯 numpy，不 import 任何内部模块**）。

为什么从 shotlib 拆出来（2026-12-12）：`shotlib` 与 `render_common` 是 2 元循环依赖——
render_common 出图后要用 `read_png` / `assert_framed` 做空帧与裁边自检，而这两个函数住在
shotlib；shotlib 又要 render_common 建相机。图像原语（读像素 / 覆盖率 / 外接框）其实是
**两端共同的底层**，下沉到这里后依赖变单向：`img_probe` ← `render_common` 与 `shotlib`，
环消除。shotlib 仍 re-export 这些名字，老调用点不改。

覆盖面（覆盖率 / 外接框 / 空帧 / 裁边）是纯 numpy，系统 python 可直跑；
本模块**不碰 bpy**（读像素留在 shotlib / render_common 各自那层）：
assert_sequence_samples 的帧读取由调用方传 reader，台账挂 `lib` 才名副其实。
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import numpy as np


def coverage(arr, bg=None, tol=0.06, stride=2):
    """前景覆盖率。bg=None 时自动取「画面外圈中位色」——不依赖色彩管理。"""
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
    """自适应「有没有东西」：透明图看 alpha 覆盖，实底图看与背景差。"""
    a = np.asarray(arr, dtype=float)
    if a.ndim != 3 or a.shape[2] < 4:
        return coverage(a)
    alpha = a[:, :, 3]
    if (alpha > 0.01).mean() < 0.985:
        return float((alpha > 0.05).mean())
    return coverage(a)


def assert_not_blank(arr, bg=None, min_cover=0.02, tol=0.06):
    """出图必须不是空的（docs/1164：相机对空出图，账上正常图是纯背景）。"""
    c = coverage(arr, bg, tol=tol)
    if c < min_cover:
        raise AssertionError(f"疑似空图：前景覆盖 {c:.3%} < {min_cover:.1%}")
    return c


def assert_sequence_samples(paths, min_cover=0.005, reader=None):
    """序列抽帧守门：只判「有没有东西」，不判构图（绕圈/摆姿贴边是合法的）。"""
    if not paths:
        raise AssertionError("序列抽帧为空")
    if reader is None:
        raise ValueError("assert_sequence_samples 需要 reader（本模块不再自带 bpy 读图）")
    rd = reader
    covers = []
    for p in paths:
        c = blank_cover(rd(p))
        covers.append((p, c))
        if c < min_cover:
            raise AssertionError("序列帧疑似空白：%s 覆盖 %.3f%% < %.2f%%"
                                 % (p, c * 100, min_cover * 100))
    return covers
