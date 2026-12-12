# -*- coding: utf-8 -*-
"""shot_report.py — 把渲染帧拼成"能看懂在测什么"的报告图

四件事：
  1) 自动裁主体（RGBA 用 alpha，RGB 用四角背景色估计）；
  2) 每格角标：档位 / 红线 / 橙 / max / gate（从 shots_compare 的 metrics.json 自动读）；
  3) 缺陷热区：吃 metrics 里的 hl_px 投影点，可画散点，也可画密度图（默认 density）；
  4) 聚焦：--focus auto 按缺陷点包围盒放大一块区域，不是全身小图。

    python _rigcheck/shot_report.py \
      --frames a.png b.png c.png --labels "静息|15°|45°" \
      --metrics "- a.json b.json" \
      --title "…" --sub "…" --foot "…" \
      --heat density --focus auto --cols 3 --out report.png

参数：
  --heat dots|density|none   热区形态（density=高斯平滑的密度图）
  --focus auto|none|<idx>    聚焦到缺陷区；auto=按 hl_px 包围盒
  --zoom 1.0                 聚焦后再放大倍数
  --annot idx:x0,y0,x1,y1|文本
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import sys, os, json, argparse
from PIL import Image, ImageDraw, ImageFont, ImageChops, ImageFilter, ImageOps
import os as _os, sys as _sys  # noqa: E402
from rigcheck_util import read_json  # noqa: E402

CJK = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"
CJK_R = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"


def font(size, bold=True):
    for p in (CJK if bold else CJK_R, CJK):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def crop_subject(im):
    """返回 (裁后图, 原图 bbox)。有 alpha 用 alpha，否则用四角中位色做差。"""
    if im.mode == "RGBA":
        a = im.split()[-1]
        bb = a.point(lambda v: 255 if v > 8 else 0).getbbox()
        return (im.crop(bb) if bb else im), bb
    rgb = im.convert("RGB")
    w, h = rgb.size
    k = max(3, min(w, h) // 40)
    px = []
    for c in (rgb.crop((0, 0, k, k)), rgb.crop((w - k, 0, w, k)),
              rgb.crop((0, h - k, k, h)), rgb.crop((w - k, h - k, w, h))):
        px += list(c.getdata())
    bg = tuple(sorted(p[i] for p in px)[len(px) // 2] for i in range(3))
    mask = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg)).convert("L") \
        .point(lambda v: 255 if v > 22 else 0)
    bb = mask.getbbox()
    return (rgb.crop(bb) if bb else rgb), bb


def fit(im, h):
    r = h / im.height
    return im.resize((max(1, int(im.width * r)), h), Image.LANCZOS)


def read_metrics(path):
    if path in ("", "-") or not os.path.exists(path):
        return {}
    d = read_json(path)
    now = d.get("now") or {}
    return {"red": now.get("red"), "orange": now.get("orange"),
            "max_mm": now.get("max_mm"), "gate": d.get("gate_mm") or now.get("gate_mm"),
            "hl_px": d.get("hl_px") or {}}


def density_layer(size, pts, gain=4.5):
    """散点 → 密度图：小网格累计 + 高斯平滑 + 红黄渐变，低密度透明。"""
    gw = max(24, size[0] // 48)
    gh = max(24, size[1] // 48)
    grid = Image.new("L", (gw, gh), 0)
    p = grid.load()
    for x, y in pts:
        ix, iy = int(x * (gw - 1)), int(y * (gh - 1))
        ix, iy = min(gw - 1, max(0, ix)), min(gh - 1, max(0, iy))
        p[ix, iy] = min(255, p[ix, iy] + 110)
    grid = grid.filter(ImageFilter.GaussianBlur(max(1.0, gw / 26)))
    grid = grid.point(lambda v: min(255, int(v * gain)))
    heat = ImageOps.colorize(grid, black=(255, 236, 180), white=(205, 20, 20)).convert("RGBA")
    alpha = grid.point(lambda v: min(190, int(v * 0.72)))
    heat.putalpha(alpha)
    return heat.resize(size, Image.BICUBIC)


def anns_for(i, specs):
    out = []
    for spec in specs:
        head, _, txt = spec.partition("|")
        idx = i
        if ":" in head:
            ci, head2 = head.split(":", 1)
            if ci.isdigit():
                idx, head = int(ci), head2
        parts = head.split(",")
        if idx == i and len(parts) == 4:
            out.append(([float(x) for x in parts], txt))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", nargs="+", required=True)
    ap.add_argument("--labels", default="")
    ap.add_argument("--metrics", default="", help="空格分隔，与 --frames 等长；用 - 占位")
    ap.add_argument("--title", default="")
    ap.add_argument("--sub", default="")
    ap.add_argument("--foot", default="")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cols", type=int, default=0)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--heat", default="density", choices=["dots", "density", "none"])
    ap.add_argument("--focus", default="none", help="auto | none | 帧序号")
    ap.add_argument("--zoom", type=float, default=1.0)
    ap.add_argument("--annot", nargs="*", default=[])
    ap.add_argument("--bg", default="255,255,255")
    a = ap.parse_args()

    labels = [s.strip() for s in a.labels.split("|")] if a.labels else []
    labels += [""] * (len(a.frames) - len(labels))
    metrics = [read_metrics(p.strip()) for p in a.metrics.split()] if a.metrics else []
    metrics = (metrics + [{}] * len(a.frames))[:len(a.frames)]

    cells = []
    for i, p in enumerate(a.frames):
        m = metrics[i]
        src = Image.open(p).convert("RGBA")
        SW, SH = src.size
        im, box = crop_subject(src)
        pts_raw = (m.get("hl_px") or {}).get(os.path.basename(p)) or []

        # 聚焦：按缺陷点包围盒裁一块，坐标同步换算
        do_focus = (a.focus == "auto" and pts_raw) or (a.focus.isdigit() and int(a.focus) == i)
        if do_focus and pts_raw and box:
            xs = [q[0] for q in pts_raw]
            ys = [q[1] for q in pts_raw]
            x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
            mx, my = (x1 - x0) * 1.0, (y1 - y0) * 1.0
            fx = [max(0.0, x0 - mx) * SW, max(0.0, y0 - my) * SH,
                  min(1.0, x1 + mx) * SW, min(1.0, y1 + my) * SH]
            ib = [max(box[0], fx[0]), max(box[1], fx[1]), min(box[2], fx[2]), min(box[3], fx[3])]
            if ib[2] - ib[0] > 30 and ib[3] - ib[1] > 30:
                # im 是已裁过的子图，坐标要减掉原主体框原点
                im = im.crop((int(ib[0] - box[0]), int(ib[1] - box[1]),
                              int(ib[2] - box[0]), int(ib[3] - box[1])))
                box = (int(ib[0]), int(ib[1]), int(ib[2]), int(ib[3]))

        white = Image.new("RGBA", im.size, (255, 255, 255, 255))
        cell = Image.alpha_composite(white, im).convert("RGB")
        if do_focus:
            cell = fit(cell, a.height)          # 聚焦后按目标高度重采样
        if a.zoom and a.zoom != 1.0:
            cell = cell.resize((int(cell.width * a.zoom), int(cell.height * a.zoom)), Image.LANCZOS)

        # 热区
        if box and pts_raw and a.heat != "none":
            bw, bh = box[2] - box[0], box[3] - box[1]
            nx = [((q[0] * SW - box[0]) / bw, (q[1] * SH - box[1]) / bh) for q in pts_raw]
            nx = [(x, y) for x, y in nx if -0.05 <= x <= 1.05 and -0.05 <= y <= 1.05]
            if nx:
                if a.heat == "density":
                    cell = Image.alpha_composite(cell.convert("RGBA"), density_layer(cell.size, nx)).convert("RGB")
                else:
                    ov = Image.new("RGBA", cell.size, (0, 0, 0, 0))
                    od = ImageDraw.Draw(ov)
                    r = max(2, int(cell.width / 200))
                    for x, y in nx:
                        od.ellipse([x * cell.width - r, y * cell.height - r,
                                    x * cell.width + r, y * cell.height + r],
                                   fill=(220, 40, 30, 165))
                    cell = Image.alpha_composite(cell.convert("RGBA"), ov).convert("RGB")
        cells.append(cell)

    cols = a.cols or len(cells)
    rows = (len(cells) + cols - 1) // cols
    pad, gap = 24, 28
    label_h, title_h = 96, (110 if a.sub else 66)
    foot_h = 30 + (26 + 24 * (a.foot.count("\n") + 1)) if a.foot else 26
    cell_w = max(c.width for c in cells)
    cell_h = max(c.height for c in cells)
    _tmpd = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    _tw = max([_tmpd.textlength(a.title, font=font(34)),
               _tmpd.textlength(a.sub, font=font(20, False)),
               ] + [0])
    W = max(pad * 2 + cols * cell_w + (cols - 1) * gap, int(_tw) + pad * 2)
    H = title_h + rows * (cell_h + label_h) + (rows - 1) * gap + foot_h
    canvas = Image.new("RGB", (W, H), tuple(int(x) for x in a.bg.split(",")))
    d = ImageDraw.Draw(canvas)

    if a.title:
        d.text((pad, 16), a.title, font=font(34), fill=(18, 18, 18))
    if a.sub:
        d.text((pad, 60), a.sub, font=font(20, False), fill=(90, 90, 90))

    y = title_h
    for r in range(rows):
        x = pad
        for c in range(cols):
            i = r * cols + c
            if i >= len(cells):
                break
            cell, m = cells[i], metrics[i]
            ox = x + (cell_w - cell.width) // 2
            oy = y + (cell_h - cell.height) // 2
            canvas.paste(cell, (ox, oy))
            for (x0, y0, x1, y1), txt in anns_for(i, a.annot):
                bx0, by0 = ox + x0 * cell.width, oy + y0 * cell.height
                bx1, by1 = ox + x1 * cell.width, oy + y1 * cell.height
                d.rectangle([bx0, by0, bx1, by1], outline=(200, 40, 30), width=3)
                ty = max(oy + 6, by0 - 30)
                tw = d.textlength(txt, font=font(18))
                tx = min(max(pad, bx0), W - pad - tw - 8)
                d.rectangle([tx - 4, ty - 2, tx + tw + 4, ty + 23], fill=(255, 255, 255))
                d.text((tx, ty), txt, font=font(18), fill=(170, 30, 25))
            ly = y + cell_h + 10
            d.text((x, ly), labels[i], font=font(22), fill=(25, 25, 25))
            bits = []
            if m.get("red") is not None:
                bits.append("红线 %s" % m["red"])
            if m.get("orange") is not None:
                bits.append("橙 %s" % m["orange"])
            if m.get("max_mm") is not None:
                bits.append("max %.1fmm" % m["max_mm"])
            col = (170, 30, 25) if (m.get("red") or 0) > 0 else (70, 70, 70)
            if bits:
                d.text((x, ly + 32), " · ".join(bits), font=font(19), fill=col)
            if m.get("gate") is not None:
                d.text((x, ly + 60), "gate %.2fmm" % m["gate"], font=font(17, False), fill=(120, 120, 120))
            x += cell_w + gap
        y += cell_h + label_h + gap

    if a.foot:
        fy = H - foot_h + 10
        d.line([pad, fy - 12, W - pad, fy - 12], fill=(212, 212, 212), width=1)
        d.rectangle([pad, fy + 4, pad + 26, fy + 19], fill=(215, 30, 25))
        d.text((pad + 34, fy), "高密度区（红线集中）", font=font(17), fill=(60, 60, 60))
        d.rectangle([pad + 250, fy + 4, pad + 276, fy + 19], fill=(250, 214, 120))
        d.text((pad + 284, fy), "低密度", font=font(17), fill=(60, 60, 60))
        if a.foot:
            _lines = a.foot.split("\n")
            for _k, _ln in enumerate(_lines):
                d.text((pad, fy + 26 + _k * 24), _ln, font=font(17, False), fill=(80, 80, 80))

    canvas.save(a.out)
    print("REPORT %s %dx%d cols=%d cells=%d heat=%s focus=%s"
          % (a.out, W, H, cols, len(cells), a.heat, a.focus), file=sys.stderr)


if __name__ == "__main__":
    main()
