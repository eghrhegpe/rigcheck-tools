# -*- coding: utf-8 -*-
"""mesh_figure.py — 判据出图（纯 numpy + PIL，不装 Blender、不开浏览器）：区域特写 + 任意平面截面

为什么存在：`mesh_render / section_compare / section_matrix` 都要 `blender -b`，云端这跳
`which blender` 是空的，「把判据画出来」只剩数字；`mesh_view.py` 只能整模前视 + 边界/非流形边，
没法放大到一处、也没法切一刀看内外。2026-12-16 真深度核对里靠「放大 + 过 p,q 切面」看到两件数字
讲不清的事：旧口径 25.6 mm 深穿在截面上只是 3.2 mm 并行贴面；袜/腿 13 mm 深穿是袜大轮廓套腿轮廓。
这类核对本仓 S3 / S3d 阶段会反复做，所以把两个纯函数能力提成常驻工具：

  1) 区域特写（正交投影 + 三角按质心深度画家排序；按件涂色、按面高亮、标点/标文字、线框）；
  2) 任意平面截面（平面与每个三角求交成线段，按件分色，叠加点/线段标注与比例尺）。

口径：
· 输入坐标单位=米（与本仓 OBJ 口径一致）；所有 *mm 参数（--center/--span/--slice-point/--mark/--dot/--seg）是毫米。
· 部件 id 来自 `part_peek`（0.1mm 焊后连通块，按顶点数降序，0 = 最大件 = 身体）；只在需要件号时才调。
· 渲图的正交排序不处理「相交三角谁在前」；截面是纯 2D 交线，没有排序问题。
· 轴约定同本仓 OBJ：y 上、正面朝 +X；别的资产用 `--view dir:nx,ny,nz` 给视角。
· 只读：不改 OBJ，只写 --out 指定的 PNG（和可选 --json 统计）。

用法（run.py 编排层入口 = raw）：

    python _rigcheck/run.py raw mesh_figure -- --in x.obj --out a.png [--view front|back|left|right|iso|dir:x,y,z]
        [--center x,y,z] [--span mm] [--size 820] [--hi 12,34] [--hi2 5,6] [--wire 15]
        [--part-color "0=118,170,238;4=255,88,70"] [--parts auto|none]
        [--mark "x,y,z,label"] [--caption "…"]

    python _rigcheck/run.py raw mesh_figure -- --in x.obj --out s.png \
        --slice-normal 1,0,0 --slice-point 0.04,0.85,-0.01 [--slice-span 80] [--slice-center x,y,z] \
        [--part-color "0=118,170,238;4=255,88,70"] [--parts auto|none] \
        [--dot "x,y,z,label"] [--seg "x1,y1,z1,x2,y2,z2,label"] [--caption "…"]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402  工具仓根唯一来源
_RIG = TOOL_REPO_ROOT
if str(_RIG / "part") not in sys.path:
    sys.path.insert(0, str(_RIG / "part"))
from proc_io import write_json  # noqa: E402

BG = (18, 20, 24)
BASE = (168, 174, 186)
BODY_BLUE = (118, 170, 238)
OTHER_GRAY = (90, 94, 106)
_FONT_CJK = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
_FONT_CJK_B = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"


def font(sz, bold=False):
    try:
        return ImageFont.truetype(_FONT_CJK_B if bold else _FONT_CJK, int(sz))
    except Exception:          # 没装 Noto CJK 的机器：退默认字体（中文会显示成方块，不出错）
        return ImageFont.load_default()


def load_obj_tris(path):
    """读 OBJ → (V[nv,3] 米, tris[nt,3] 0-based)。多边形按扇形三角化，与 self_intersect/si_cluster 同序。"""
    verts, tris = [], []
    with open(path, "r", encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            if line.startswith("v "):
                p = line.split()
                verts.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith("f "):
                idx = []
                for tok in line.split()[1:]:
                    i = int(tok.split("/")[0])
                    idx.append(i - 1 if i > 0 else len(verts) + i)
                for k in range(1, len(idx) - 1):
                    tris.append((idx[0], idx[k], idx[k + 1]))
    V = np.asarray(verts, dtype=np.float64).reshape(-1, 3)
    T = np.asarray(tris, dtype=np.int64).reshape(-1, 3)
    return V, T


def tri_parts(path, tris):
    """三角 → 件号（part_peek 0.1mm 焊后连通块，按三角首顶点归属件；与 si_cluster/true_depth 同口径）。"""
    from core import part_peek
    pk = part_peek.analyze(str(path), vertex_maps=True, with_bowtie=False)
    vc = np.asarray(pk["vertex_comp"], dtype=np.int64)
    return vc[tris[:, 0]]


def view_axes(view):
    """视角名 → (to_cam 指向相机, right 屏幕右, up 屏幕上)。支持 front/back/left/right/iso/dir:x,y,z。"""
    if view.startswith("dir:"):
        t = np.array([float(x) for x in view[4:].split(",")], dtype=np.float64)
    elif view == "front":
        t = np.array([1.0, 0.0, 0.0])       # 本仓 OBJ：面朝 +X
    elif view == "back":
        t = np.array([-1.0, 0.0, 0.0])
    elif view == "left":
        t = np.array([0.0, 0.0, 1.0])
    elif view == "right":
        t = np.array([0.0, 0.0, -1.0])
    elif view == "iso":
        t = np.array([1.0, 0.32, 0.55])     # 正面偏左 3/4 俯视
    else:
        raise ValueError("未知 view：%s（front|back|left|right|iso|dir:x,y,z）" % view)
    ln = np.linalg.norm(t)
    if ln < 1e-12:
        raise ValueError("view 方向为零向量")
    t = t / ln
    up_w = np.array([0.0, 1.0, 0.0])
    if abs(float(t @ up_w)) > 0.99:         # 正俯/正仰：换 z 当屏幕上方
        up_w = np.array([0.0, 0.0, -1.0])
    right = np.cross(up_w, t)
    right = right / np.linalg.norm(right)
    up = np.cross(t, right)
    return t, right, up


def _put_caption(dr, size, caption):
    if not caption:
        return
    fs = max(12, min(max(15, size // 32), int(size * 0.98 / max(1, len(caption)))))
    dr.rectangle([0, 0, size, 34], fill=(0, 0, 0))
    dr.text((8, 4), caption, font=font(fs, True), fill=(240, 240, 240))


def _scale_bar(dr, size, px_per_mm):
    """比例尺取 1-2-5 档里最接近画幅 18% 的长度：放大图是 10 mm，全身图自动跳到 100/200 mm。"""
    target = size * 0.18
    steps = (0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 50.0, 100.0, 200.0, 500.0)
    mm = min(steps, key=lambda v: abs(v * px_per_mm - target))
    ln = mm * px_per_mm
    dr.line([(24, size - 30), (24 + ln, size - 30)], fill=(230, 230, 230), width=3)
    dr.text((24, size - 52), "%g mm" % mm, font=font(14), fill=(230, 230, 230))


def render(V, tris, out, *, tri_comp=None, view="front", center_mm=None, span_mm=None, size=820,
           hi=None, hi2=None, hi_color=(255, 70, 56), hi2_color=(255, 158, 40),
           wire_parts=None, part_colors=None, marks=None, caption=None, base=BASE, bg=BG):
    """正交渲一张（可放大到 center_mm ± span_mm 的区域）。返回 {faces, vis, span_mm, out}。"""
    t, right, up = view_axes(view)
    U = V @ right
    W = V @ up
    if not span_mm:
        span_mm = float(max(U.max() - U.min(), W.max() - W.min()) * 1.04 * 1000.0) if len(V) else 100.0
    if center_mm is None:
        cen = ((U.min() + U.max()) / 2.0) * right + ((W.min() + W.max()) / 2.0) * up
    else:
        cen = np.asarray(center_mm, dtype=np.float64) / 1000.0
    cu = float(cen @ right)
    cw = float(cen @ up)
    half = span_mm / 2000.0
    sx = (U - (cu - half)) / (2.0 * half) * size
    sy = size - (W - (cw - half)) / (2.0 * half) * size
    x0 = np.minimum(np.minimum(sx[tris[:, 0]], sx[tris[:, 1]]), sx[tris[:, 2]])
    x1 = np.maximum(np.maximum(sx[tris[:, 0]], sx[tris[:, 1]]), sx[tris[:, 2]])
    y0 = np.minimum(np.minimum(sy[tris[:, 0]], sy[tris[:, 1]]), sy[tris[:, 2]])
    y1 = np.maximum(np.maximum(sy[tris[:, 0]], sy[tris[:, 1]]), sy[tris[:, 2]])
    vis = np.nonzero((x1 >= -2) & (x0 <= size + 2) & (y1 >= -2) & (y0 <= size + 2))[0]

    P0 = V[tris[:, 0]]; P1 = V[tris[:, 1]]; P2 = V[tris[:, 2]]
    N = np.cross(P1 - P0, P2 - P0)
    nn = np.linalg.norm(N, axis=1, keepdims=True)
    nn[nn < 1e-15] = 1.0
    shade = 0.38 + 0.62 * np.abs((N / nn) @ (0.35 * right + 0.45 * up + 0.82 * t))
    depth = ((V @ t)[tris[:, 0]] + (V @ t)[tris[:, 1]] + (V @ t)[tris[:, 2]]) / 3.0

    img = Image.new("RGB", (size, size), bg)
    dr = ImageDraw.Draw(img)
    hi = set(int(i) for i in (hi or ()))
    hi2 = set(int(i) for i in (hi2 or ()))
    pc = {int(k): tuple(v) for k, v in (part_colors or {}).items()}
    for fi in vis[np.argsort(depth[vis], kind="stable")]:
        a, b, c = int(tris[fi, 0]), int(tris[fi, 1]), int(tris[fi, 2])
        if fi in hi:
            col = hi_color
        elif fi in hi2:
            col = hi2_color
        else:
            s = float(shade[fi])
            bc = base
            if pc and tri_comp is not None and int(tri_comp[fi]) in pc:
                bc = pc[int(tri_comp[fi])]
            col = (int(bc[0] * s), int(bc[1] * s), int(bc[2] * s))
        dr.polygon([(sx[a], sy[a]), (sx[b], sy[b]), (sx[c], sy[c])], fill=col)
    if wire_parts and tri_comp is not None:
        wp = set(int(i) for i in wire_parts)
        for fi in vis:
            if int(tri_comp[fi]) in wp:
                a, b, c = int(tris[fi, 0]), int(tris[fi, 1]), int(tris[fi, 2])
                wc = pc.get(int(tri_comp[fi]), (255, 255, 255))
                dr.line([(sx[a], sy[a]), (sx[b], sy[b]), (sx[c], sy[c]), (sx[a], sy[a])], fill=wc, width=1)
    if marks:
        f = font(max(14, size // 34), True)
        for (mx, my, mz, label, col) in marks:
            p = np.array([mx, my, mz], dtype=np.float64) / 1000.0
            px = (float(p @ right) - (cu - half)) / (2.0 * half) * size
            py = size - (float(p @ up) - (cw - half)) / (2.0 * half) * size
            if 0 <= px <= size and 0 <= py <= size:
                rr = max(6, size // 44)
                dr.ellipse([px - rr, py - rr, px + rr, py + rr], outline=col, width=3)
                if label:
                    dr.text((px + rr + 4, py - rr - 4), label, font=f, fill=col)
    _put_caption(dr, size, caption)
    _scale_bar(dr, size, size / span_mm)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return {"faces": int(len(tris)), "vis": int(len(vis)), "span_mm": round(float(span_mm), 2), "out": str(out)}


def plane_segments(V, tris, normal, point):
    """平面 {x : n·x = n·p} 与全部三角的交线段。返回 (segs[k,2,3], tri_idx[k])。"""
    n = np.asarray(normal, dtype=np.float64)
    ln = float(np.linalg.norm(n))
    if ln < 1e-15:
        raise ValueError("normal 为零向量")
    n = n / ln
    c = float(n @ np.asarray(point, dtype=np.float64))
    d = V @ n - c
    d3 = d[tris]
    s = (d3 > 0).sum(1)
    keep = np.nonzero((s == 1) | (s == 2))[0]
    if len(keep) == 0:
        return np.zeros((0, 2, 3)), keep
    dk = d3[keep]
    tk = tris[keep]
    pts = []
    for k in range(3):
        a = tk[:, k]; b = tk[:, (k + 1) % 3]
        da = dk[:, k]; db = dk[:, (k + 1) % 3]
        cr = (da > 0) != (db > 0)
        den = da - db
        tt = np.where(cr, da / np.where(np.abs(den) > 1e-30, den, 1.0), 0.0)
        pts.append(V[a] + (V[b] - V[a]) * tt[:, None])
    e = [((dk[:, k] > 0) != (dk[:, (k + 1) % 3] > 0)) for k in range(3)]
    cnt = e[0].astype(int) + e[1].astype(int) + e[2].astype(int)
    good = np.nonzero(cnt == 2)[0]
    segs = np.empty((len(good), 2, 3), dtype=np.float64)
    for j, i in enumerate(good):
        ks = [k for k in range(3) if e[k][i]]
        segs[j, 0] = pts[ks[0]][i]
        segs[j, 1] = pts[ks[1]][i]
    # 顶点恰好落在平面上 → 退化零长线段（交在角点），去掉；否则贴面切时角落会冒出一堆点
    ok = np.linalg.norm(segs[:, 0] - segs[:, 1], axis=1) > 1e-9
    return segs[ok], keep[good][ok]


def _plane_basis(n):
    up = np.array([0.0, 1.0, 0.0])
    if abs(float(n @ up)) > 0.85:
        up = np.array([0.0, 0.0, 1.0])
    e1 = np.cross(up, n)
    e1 = e1 / np.linalg.norm(e1)
    e2 = np.cross(n, e1)
    return e1, e2


def render_section(V, tris, out, *, normal, point_mm, tri_comp=None, part_colors=None,
                   center_mm=None, span_mm=None, size=820, dots=None, segs_marks=None,
                   caption=None, bg=BG, body_part=0, body_color=BODY_BLUE, other_color=OTHER_GRAY):
    """任意平面切一刀：画所有三角与该平面的交线段（按件分色）+ 点/线段标注 + 比例尺。

    part_colors: {件号: (r,g,b)}；给了就把对应件画粗。tri_comp 给了时最大件(body_part)默认蓝。
    dots: [(x_mm,y_mm,z_mm,label,color)]；segs_marks: [(p_mm[3], q_mm[3], label, color)]。
    返回 {segments, parts, span_mm, out}。
    """
    n = np.asarray(normal, dtype=np.float64)
    n = n / np.linalg.norm(n)
    pt = np.asarray(point_mm, dtype=np.float64) / 1000.0
    segs, tidx = plane_segments(V, tris, n, pt)
    e1, e2 = _plane_basis(n)
    u = segs @ e1
    v = segs @ e2
    pc = {int(k): tuple(vv) for k, vv in (part_colors or {}).items()}
    if tri_comp is not None and body_part not in pc:
        pc[body_part] = body_color
    if not span_mm:
        if len(segs):
            span_mm = float(max(u.max() - u.min(), v.max() - v.min()) * 1.12 * 1000.0)
            span_mm = max(span_mm, 20.0)
        else:
            span_mm = 100.0
    if center_mm is None:
        cu = float(pt @ e1) if not len(segs) else float((u.min() + u.max()) / 2.0)
        cv = float(pt @ e2) if not len(segs) else float((v.min() + v.max()) / 2.0)
    else:
        c3 = np.asarray(center_mm, dtype=np.float64) / 1000.0
        cu = float(c3 @ e1)
        cv = float(c3 @ e2)
    half = span_mm / 2000.0
    px = (u - (cu - half)) / (2.0 * half) * size
    py = size - (v - (cv - half)) / (2.0 * half) * size

    img = Image.new("RGB", (size, size), bg)
    dr = ImageDraw.Draw(img)
    inwin = (px.max(1) >= -4) & (px.min(1) <= size + 4) & (py.max(1) >= -4) & (py.min(1) <= size + 4) if len(segs) else np.zeros(0, bool)
    # 先画「其他件」细灰线，再画着色件粗线（同一条交线不会被细线盖住）
    order = np.nonzero(inwin)[0]
    if tri_comp is None:
        for i in order:
            dr.line([(px[i, 0], py[i, 0]), (px[i, 1], py[i, 1])], fill=(170, 176, 188), width=2)
    else:
        for i in order:
            if int(tri_comp[int(tidx[i])]) not in pc:
                dr.line([(px[i, 0], py[i, 0]), (px[i, 1], py[i, 1])], fill=other_color, width=1)
        for i in order:
            part = int(tri_comp[int(tidx[i])])
            if part in pc:
                dr.line([(px[i, 0], py[i, 0]), (px[i, 1], py[i, 1])], fill=pc[part], width=3)

    def to_px(p3):
        a = float(np.asarray(p3, dtype=np.float64) @ e1) / 1000.0
        b = float(np.asarray(p3, dtype=np.float64) @ e2) / 1000.0
        return ((a - (cu - half)) / (2.0 * half) * size, size - (b - (cv - half)) / (2.0 * half) * size)

    f15 = font(15)
    f17 = font(17, True)
    for (p3, q3, label, col) in (segs_marks or ()):
        pp = to_px(p3); qq = to_px(q3)
        dr.line([pp, qq], fill=col, width=3)
        for pt2 in (pp, qq):
            dr.ellipse([pt2[0] - 6, pt2[1] - 6, pt2[0] + 6, pt2[1] + 6], fill=col, outline=(0, 0, 0))
        if label:
            dr.text((max(pp[0], qq[0]) + 10, min(pp[1], qq[1]) - 22), label, font=f17, fill=col)
    for (mx, my, mz, label, col) in (dots or ()):
        pp = to_px((mx, my, mz))
        dr.ellipse([pp[0] - 7, pp[1] - 7, pp[0] + 7, pp[1] + 7], fill=col, outline=(0, 0, 0))
        if label:
            dr.text((pp[0] + 10, pp[1] - 22), label, font=f15, fill=col)
    # 图例（最多 8 条）
    present = []
    if tri_comp is not None and len(segs):
        present = sorted(set(int(tri_comp[int(t)]) for t in tidx) & set(pc.keys()))
    for k, part in enumerate(present[:8]):
        col = pc[part]
        dr.rectangle([size - 150, 44 + k * 22, size - 134, 58 + k * 22], fill=col)
        dr.text((size - 128, 42 + k * 22), "#%d 截面" % part, font=font(14), fill=(225, 225, 225))
    _put_caption(dr, size, caption)
    _scale_bar(dr, size, size / span_mm)
    dr.rectangle([0, 0, size - 1, size - 1], outline=(60, 62, 70))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return {"segments": int(len(segs)), "span_mm": round(float(span_mm), 2), "out": str(out)}


# ------------------------------------------------------------------ CLI 解析

def _nums(s):
    return [float(x) for x in s.replace(";", ",").split(",") if x.strip() != ""]


def parse_part_colors(specs):
    """["0=118,170,238", "4=255,88,70"] → {0: (118,170,238), 4: (255,88,70)}。"""
    out = {}
    for s in specs or ():
        for item in str(s).split(";"):
            item = item.strip()
            if not item:
                continue
            k, v = item.split("=", 1)
            rgb = [int(round(x)) for x in _nums(v)]
            if len(rgb) < 3:
                raise ValueError("颜色要 r,g,b 三个数：%r" % item)
            out[int(k)] = (rgb[0], rgb[1], rgb[2])
    return out


def _parse_xyz_label(s, nfix, with_color=True):
    """x,y[,z…] 固定 nfix 个数 + 可选 label + 可选 r,g,b → (nums, label, color|None)。"""
    toks = [t.strip() for t in s.split(",")]
    nums = [float(t) for t in toks[:nfix]]
    rest = toks[nfix:]
    color = None
    if with_color and len(rest) >= 3:
        try:
            color = tuple(int(round(float(x))) for x in rest[-3:])
            rest = rest[:-3]
        except ValueError:
            color = None
    label = ",".join(rest) if rest else ""
    return nums, label, color


def _parse_marks(items):
    out = []
    for s in items or ():
        ns, label, col = _parse_xyz_label(s, 3)
        out.append((ns[0], ns[1], ns[2], label, col or (255, 225, 60)))
    return out


def _parse_dots(items):
    out = []
    for s in items or ():
        ns, label, col = _parse_xyz_label(s, 3)
        out.append((ns[0], ns[1], ns[2], label, col or (0, 240, 255)))
    return out


def _parse_segs(items):
    out = []
    for s in items or ():
        ns, label, col = _parse_xyz_label(s, 6)
        out.append((ns[:3], ns[3:6], label, col or (255, 240, 90)))
    return out


def _glue_negative(argv):
    """argparse 会把 `--slice-normal -0.68,0.74,0` 的负值当选项 → 先粘成 `--slice-normal=-0.68,…`。"""
    out, i = [], 0
    while i < len(argv):
        t = argv[i]
        if (t.startswith("--") and "=" not in t and i + 1 < len(argv)
                and argv[i + 1].startswith("-") and not argv[i + 1].startswith("--")):
            try:
                float(argv[i + 1].split(",")[0])
                out.append(t + "=" + argv[i + 1])
                i += 2
                continue
            except ValueError:
                pass
        out.append(t)
        i += 1
    return out


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="mesh_figure",
                                 description="纯 PIL 判据出图：区域特写（默认）/ 任意平面截面（给 --slice-normal + --slice-point）")
    ap.add_argument("--in", dest="src", required=True, help="输入 .obj")
    ap.add_argument("--out", required=True, help="输出 .png")
    ap.add_argument("--size", type=int, default=820)
    ap.add_argument("--view", default="front", help="front|back|left|right|iso|dir:nx,ny,nz")
    ap.add_argument("--center", default="", help="画面中心 x,y,z（毫米）；默认取画面投影中点")
    ap.add_argument("--span", type=float, default=0.0, help="画面跨度（毫米）；默认铺满")
    ap.add_argument("--hi", default="", help="高亮面索引（红），逗号分隔")
    ap.add_argument("--hi2", default="", help="次高亮面索引（橙），逗号分隔")
    ap.add_argument("--wire", default="", help="只画线框的件号，逗号分隔")
    ap.add_argument("--part-color", action="append", default=[], help='"件号=r,g,b;…"（渲图=底色，截面=线色）')
    ap.add_argument("--parts", default="auto", choices=("auto", "none"), help="是否调 part_peek 取件号（默认 auto）")
    ap.add_argument("--mark", action="append", default=[], help='"x,y,z[,label[,r,g,b]]" 圆圈标注')
    ap.add_argument("--caption", default="")
    ap.add_argument("--slice-normal", default="", help="截面法线 nx,ny,nz")
    ap.add_argument("--slice-point", default="", help="截面上一点 x,y,z（毫米）")
    ap.add_argument("--slice-span", type=float, default=0.0)
    ap.add_argument("--slice-center", default="", help="截面画面中心 x,y,z（毫米）")
    ap.add_argument("--dot", action="append", default=[], help='"x,y,z[,label[,r,g,b]]" 实心点标注')
    ap.add_argument("--seg", action="append", default=[], help='"x1,y1,z1,x2,y2,z2[,label[,r,g,b]]" 线段标注')
    ap.add_argument("--json", default="", help="可选：统计落 JSON")
    a = ap.parse_args(_glue_negative(list(argv if argv is not None else sys.argv[1:])))

    if not os.path.isfile(a.src):
        print("mesh_figure：找不到输入 %s" % a.src)
        return 2
    V, tris = load_obj_tris(a.src)
    if len(tris) == 0:
        print("mesh_figure：%s 没有可渲染的面" % a.src)
        return 2
    try:
        pc = parse_part_colors(a.part_color)
        hi = [int(x) for x in a.hi.split(",") if x.strip()] if a.hi else []
        hi2 = [int(x) for x in a.hi2.split(",") if x.strip()] if a.hi2 else []
        wire = [int(x) for x in a.wire.split(",") if x.strip()] if a.wire else []
        marks = _parse_marks(a.mark)
    except ValueError as e:
        print("mesh_figure：参数解析失败 %s" % e)
        return 2

    is_slice = bool(a.slice_normal or a.slice_point)
    if is_slice and not (a.slice_normal and a.slice_point):
        print("mesh_figure：截面模式要同时给 --slice-normal 与 --slice-point")
        return 2

    tri_comp = None
    if a.parts != "none":
        try:
            tri_comp = tri_parts(a.src, tris)
        except Exception as e:     # part_peek 读不动（异常 OBJ）时退回单色，不让出图中断
            print("mesh_figure：part_peek 不可用（%s），退回单色" % e)
            tri_comp = None

    if is_slice:
        try:
            normal = _nums(a.slice_normal)
            point = _nums(a.slice_point)
            if len(normal) != 3 or len(point) != 3:
                raise ValueError("slice-normal / slice-point 要 3 个数")
            cent = _nums(a.slice_center) if a.slice_center else None
            dots = _parse_dots(a.dot)
            segs_m = _parse_segs(a.seg)
        except ValueError as e:
            print("mesh_figure：截面参数解析失败 %s" % e)
            return 2
        st = render_section(V, tris, a.out, normal=normal, point_mm=point, tri_comp=tri_comp,
                            part_colors=pc, center_mm=cent, span_mm=a.slice_span or None, size=a.size,
                            dots=dots, segs_marks=segs_m, caption=a.caption or None)
        print("%s  截面交线 %d  跨度 %.0f mm" % (st["out"], st["segments"], st["span_mm"]))
    else:
        try:
            cent = _nums(a.center) if a.center else None
        except ValueError:
            print("mesh_figure：--center 要 x,y,z 三个数")
            return 2
        try:
            st = render(V, tris, a.out, tri_comp=tri_comp, view=a.view, center_mm=cent, span_mm=a.span or None,
                        size=a.size, hi=hi, hi2=hi2, wire_parts=wire, part_colors=pc, marks=marks,
                        caption=a.caption or None)
        except ValueError as e:
            print("mesh_figure：%s" % e)
            return 2
        print("%s  面 %d  可见 %d  跨度 %.0f mm" % (st["out"], st["faces"], st["vis"], st["span_mm"]))
    if a.json:
        write_json(Path(a.json), st, indent=2)
    return 0


if __name__ == "__main__":
    sys.exit(main())