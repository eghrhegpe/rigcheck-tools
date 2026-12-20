# -*- coding: utf-8 -*-
"""uv_area_budget_render.py — uv_area_budget 的三视连通件渲染逻辑。

从 tools/uv/uv_area_budget.py 拆出：视图轴选择、面积色阶、字体加载、z-buffer
三角形渲染与图例/壳编号。保持原有 PNG 输出逐像素语义不变。
"""
import math
from collections import defaultdict

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _views(lo, hi, span):
    up = int(np.argmax(hi - lo))
    h, names = [a for a in (0, 1, 2) if a != up], "XYZ"
    return [("front (depth=%s, up=%s)" % (names[h[0]], names[up]), h[0], h[1], up),
            ("side  (depth=%s, up=%s)" % (names[h[1]], names[up]), h[1], h[0], up),
            ("top   (depth=%s)" % names[up], up, h[0], h[1])]


# 密度/面积色阶锚点（冷→暖）；碎壳红单独留给 FACE_FRAGMENT_SHELL，色阶不含红。
_AREA_RAMP = [(40, 92, 168), (44, 150, 190), (86, 190, 170), (214, 196, 96), (238, 148, 62)]


def _area_color(share):
    s = max(0.0, min(1.0, share))
    t = math.log10(s * 100.0 + 1.0) / math.log10(101.0)
    x = t * (len(_AREA_RAMP) - 1)
    i = min(int(x), len(_AREA_RAMP) - 2)
    f = x - i
    a, b = _AREA_RAMP[i], _AREA_RAMP[i + 1]
    return tuple(int(a[k] + (b[k] - a[k]) * f) for k in range(3))


def _load_render_fonts(ss):
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 22 * ss)
        fs = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 16 * ss)
    except Exception:
        font = fs = ImageFont.load_default()
    try:
        fcjk = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 15 * ss)
        fleg = ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 13 * ss)
    except Exception:
        fcjk = fleg = fs
    return font, fs, fcjk, fleg


class _ViewRenderer:

    def __init__(self, ctx):
        self.tris, self.P, self.frag = ctx["tris"], ctx["P"], ctx["frag"]
        self.palette, self.panel, self.ss = ctx["palette"], ctx["panel"], ctx["ss"]
        self.lo, self.span = ctx["lo"], ctx["span"]

    def _paint_triangle(self, zc, tr):
        zb, cb, X, Y, pz, dep = zc["zb"], zc["cb"], zc["X"], zc["Y"], zc["pz"], zc["dep"]
        a, b, c, _uva, _uvb, _uvc, sh, _isl = tr
        ss, panel, P = self.ss, self.panel, self.P
        x0, x1, x2 = [v * ss for v in (X[a], X[b], X[c])]
        y0, y1, y2 = [v * ss for v in (Y[a], Y[b], Y[c])]
        z0, z1, z2 = pz[a], pz[b], pz[c]
        xmin, xmax = max(int(math.floor(min(x0, x1, x2))), 0), min(int(math.ceil(max(x0, x1, x2))), panel * ss - 1)
        ymin, ymax = max(int(math.floor(min(y0, y1, y2))), 0), min(int(math.ceil(max(y0, y1, y2))), panel * ss - 1)
        if xmax < xmin or ymax < ymin:
            return
        XX, YY = np.meshgrid(np.arange(xmin, xmax + 1) + 0.5, np.arange(ymin, ymax + 1) + 0.5)
        d = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(d) < 1e-12:
            return
        w0 = ((y1 - y2) * (XX - x2) + (x2 - x1) * (YY - y2)) / d
        w1 = ((y2 - y0) * (XX - x2) + (x0 - x2) * (YY - y2)) / d
        w2 = 1.0 - w0 - w1
        inside = (w0 >= -1e-9) & (w1 >= -1e-9) & (w2 >= -1e-9)
        if not inside.any():
            return
        z = w0 * z0 + w1 * z1 + w2 * z2
        sub_z = zb[ymin:ymax + 1, xmin:xmax + 1]
        hit = inside & (z > sub_z)
        if not hit.any():
            return
        nvec = np.cross(P[b] - P[a], P[c] - P[a])
        nn = float(np.linalg.norm(nvec))
        if nn > 0:
            nvec = nvec / nn
            if nvec[dep] > 0:
                nvec = -nvec
            lam = max(0.3, float(abs(np.dot(nvec, np.array([0.4, 0.6, 0.7])))))
        else:
            lam = 0.6
        col = (255, 70, 70) if sh in self.frag else (
            self.palette[sh] if sh < len(self.palette) else (200, 200, 200))
        cb[ymin:ymax + 1, xmin:xmax + 1][hit] = [min(255, int(cc * lam)) for cc in col]
        sub_z[hit] = z[hit]

    def render_view(self, view):
        _name, dep, ua, va = view
        P, panel, ss, lo, span = self.P, self.panel, self.ss, self.lo, self.span
        X = (P[:, ua] - lo[ua]) / span * (panel - 40) + 20
        Y = (1.0 - (P[:, va] - lo[va]) / span) * (panel - 40) + 30
        pz = (P[:, dep] - lo[dep]) / span
        cb = np.zeros((panel * ss, panel * ss, 3), dtype=np.uint8)
        zc = {"zb": np.full((panel * ss, panel * ss), -1e18), "cb": cb,
              "X": X, "Y": Y, "pz": pz, "dep": dep}
        for tr in self.tris:
            self._paint_triangle(zc, tr)
        return cb


def _draw_shell_labels(ctx, view):
    dep, ua, va = view[1], view[2], view[3]
    P, lo, span, panel, ss = ctx["P"], ctx["lo"], ctx["span"], ctx["panel"], ctx["ss"]
    for sh in ctx["labels"]:
        pts = ctx["shells_pts"].get(sh)
        if not pts:
            continue
        arr = P[pts]
        cx, cy = float(arr[:, ua].mean()), float(arr[:, va].mean())
        sx = (cx - lo[ua]) / span * (panel - 40) * ss + 20 * ss
        sy = (1.0 - (cy - lo[va]) / span) * (panel - 40) * ss + 30 * ss
        ctx["draw"].text((sx, sy), str(sh), fill=(255, 255, 255), font=ctx["font"],
                         stroke_width=2 * ss, stroke_fill=(0, 0, 0))


def _draw_area_legend(ctx):
    draw, panel, ss = ctx["draw"], ctx["panel"], ctx["ss"]
    lx, ly, lw, lh = 10 * ss, (panel + 10) * ss, 300 * ss, 10 * ss
    for i in range(lw):
        x = i / max(lw - 1, 1) * (len(_AREA_RAMP) - 1)
        k = min(int(x), len(_AREA_RAMP) - 2)
        f = x - k
        a, b = _AREA_RAMP[k], _AREA_RAMP[k + 1]
        draw.rectangle((lx + i, ly, lx + i, ly + lh),
                       fill=tuple(int(a[j] + (b[j] - a[j]) * f) for j in range(3)))
    draw.rectangle((lx, ly, lx + lw, ly + lh), outline=(110, 110, 120), width=ss)
    draw.text((lx + lw + 10 * ss, ly - 2 * ss), "壳面积份额（对数）：小 ← → 大",
              fill=(205, 205, 212), font=ctx["fleg"])
    draw.text((10 * ss, (panel + 28) * ss),
              "颜色 = 该壳 3D 面积份额（0.1mm 焊后连通块）；编号 = 面积最大的 %d 个壳" % ctx["label_top"],
              fill=(205, 205, 212), font=ctx["fcjk"])
    draw.text((10 * ss, (panel + 52) * ss),
              "红 = 上部碎壳候选（几何属性，UV 改不了）；密度过/欠分配见右侧表格 flags 列",
              fill=(205, 205, 212), font=ctx["fcjk"])


def render_png(tris, P, rows, n_shell, out_png, label_top):
    """三视连通件渲染 + 大件编号 + 碎壳高亮（2× 超采样，语义色阶）。"""
    lo, hi = P.min(axis=0), P.max(axis=0)
    span = float((hi - lo).max()) or 1.0
    by_shell = {r["shell"]: r for r in rows}
    palette = [_area_color(by_shell[s].get("area3_share", 0.0) if s in by_shell else 0.0)
               for s in range(max(n_shell, 0))]
    frag = {r["shell"] for r in rows if "FACE_FRAGMENT_SHELL" in r["flags"]}
    labels = [r["shell"] for r in rows[:label_top]]
    shells_pts = defaultdict(list)
    for (a, b, c, uva, uvb, uvc, sh, isl) in tris:
        shells_pts[sh].append(a); shells_pts[sh].append(b); shells_pts[sh].append(c)
    views = _views(lo, hi, span)
    panel, ss, foot = 700, 2, 92
    W, H = panel * 3, panel + foot
    img = Image.new("RGB", (W * ss, H * ss), (18, 18, 22))
    draw = ImageDraw.Draw(img)
    font, fs, fcjk, fleg = _load_render_fonts(ss)
    ctx = {"tris": tris, "P": P, "palette": palette, "frag": frag, "panel": panel, "ss": ss,
           "lo": lo, "span": span, "labels": labels, "shells_pts": shells_pts, "draw": draw,
           "font": font, "fleg": fleg, "fcjk": fcjk, "label_top": label_top}
    renderer = _ViewRenderer(ctx)
    for vi, (name, dep, ua, va) in enumerate(views):
        cb = renderer.render_view((name, dep, ua, va))
        img.paste(Image.fromarray(cb), (vi * panel * ss, 30 * ss))
        draw.text((vi * panel * ss + 10 * ss, 6 * ss), name, fill=(230, 230, 235), font=fs)
        if vi == 0:
            _draw_shell_labels(ctx, (name, dep, ua, va))
    _draw_area_legend(ctx)
    img.resize((W, H), Image.LANCZOS).save(out_png)
    print("png →", out_png)
