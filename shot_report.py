# -*- coding: utf-8 -*-
"""shot_report.py — 把渲染帧拼成"能看懂在测什么"的报告图

旧图的问题：人物只占画面一角、没有门限/读数/档位标注、看不出拍的是什么。
本工具做四件事：
  1) 自动裁主体（RGBA 用 alpha，RGB 用四角背景色估计），统一高度；
  2) 每格加角标：档位名 / 红线 / 橙 / max / gate（可从 shots_compare 的 metrics.json 自动读）；
  3) 顶栏标题 + 底栏口径与图例 + 可选部位引线标注；
  4) 单列、多列网格自动排。

    python _rigcheck/shot_report.py \
      --frames a.png b.png c.png \
      --labels "静息|三节各5°(15°)|三节各15°(45°)" \
      --metrics a.json b.json c.json \
      --title "形变夹具三档（茉子制服·缝合版）" \
      --foot "gate 8.92mm；红线=边长变化>17.8mm；FK 三节各转 1/3" \
      --out report.png [--cols 3] [--height 760] [--annot "x0,y0,x1,y1|文本" ...]

--annot 坐标按原帧宽高归一化 0–1，画框+引线，用于标"红线落点"这类部位说明。
"""
import sys, os, json, argparse
from PIL import Image, ImageDraw, ImageFont, ImageChops

CJK = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc"
CJK_R = "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc"


def font(size, bold=True):
    for p in (CJK if bold else CJK_R, CJK):
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def crop_subject(im):
    """有 alpha 用 alpha；否则用四角中位色当背景做差。返回 (图, 原图bbox)。"""
    if im.mode == "RGBA":
        a = im.split()[-1]
        bb = a.point(lambda v: 255 if v > 8 else 0).getbbox()
        return (im.crop(bb) if bb else im), bb
    rgb = im.convert("RGB")
    w, h = rgb.size
    k = max(3, min(w, h) // 40)
    corners = [rgb.crop((0, 0, k, k)), rgb.crop((w - k, 0, w, k)),
               rgb.crop((0, h - k, k, h)), rgb.crop((w - k, h - k, w, h))]
    px = []
    for c in corners:
        px += list(c.getdata())
    bg = tuple(sorted(p[i] for p in px)[len(px) // 2] for i in range(3))
    diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, bg)).convert("L")
    mask = diff.point(lambda v: 255 if v > 22 else 0)
    bb = mask.getbbox()
    return (rgb.crop(bb) if bb else rgb), bb


def read_metrics(path):
    if path in ("", "-") or not os.path.exists(path):
        return {}
    d = json.load(open(path))
    now = d.get("now") or {}
    return {"red": now.get("red"), "orange": now.get("orange"),
            "max_mm": now.get("max_mm"), "gate": d.get("gate_mm") or now.get("gate_mm"),
            "tag": d.get("tag"), "pose": d.get("pose"), "hl_px": d.get("hl_px") or {}}


def fit(im, h):
    r = h / im.height
    return im.resize((max(1, int(im.width * r)), h), Image.LANCZOS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--frames", nargs="+", required=True)
    ap.add_argument("--labels", default="", help="用 | 分隔")
    ap.add_argument("--metrics", default="", help="空格分隔，与 --frames 等长；用 - 占位")
    ap.add_argument("--title", default="")
    ap.add_argument("--sub", default="", help="标题下第二行")
    ap.add_argument("--foot", default="", help="底栏口径/图例")
    ap.add_argument("--out", required=True)
    ap.add_argument("--cols", type=int, default=0, help="0=按帧数一行")
    ap.add_argument("--height", type=int, default=720, help="每格主体高度(px)")
    ap.add_argument("--annot", nargs="*", default=[], help="x0,y0,x1,y1|文本（归一化坐标，作用在第 idx 格：idx:x0,...）")
    ap.add_argument("--bg", default="255,255,255")
    a = ap.parse_args()

    labels = [s.strip() for s in a.labels.split("|")] if a.labels else [""] * len(a.frames)
    labels += [""] * (len(a.frames) - len(labels))
    metrics = [read_metrics(p.strip()) for p in a.metrics.split()] if a.metrics else []
    metrics = (metrics + [{}] * len(a.frames))[:len(a.frames)]

    cells, anns = [], {}
    for i, p in enumerate(a.frames):
        m = metrics[i]
        src = Image.open(p).convert("RGBA")
        SW, SH = src.size
        im, box = crop_subject(src)
        white = Image.new("RGBA", im.size, (255, 255, 255, 255))
        flat = Image.alpha_composite(white, im).convert("RGB")   # 透明背景压白底，别变黑
        cell = fit(flat, a.height)
        # 缺陷热区：从 metrics.hl_px 取该帧的红/橙边投影点，贴回裁剪后的图
        if box and m.get("hl_px"):
            pts = m["hl_px"].get(os.path.basename(p))
            if pts:
                ov = Image.new("RGBA", cell.size, (0, 0, 0, 0))
                od = ImageDraw.Draw(ov)
                bw, bh = box[2] - box[0], box[3] - box[1]
                for px, py in pts:
                    cx = (px * SW - box[0]) / bw * cell.width
                    cy = (py * SH - box[1]) / bh * cell.height
                    r = max(2, int(cell.width / 220))
                    od.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(220, 40, 30, 150))
                cell = Image.alpha_composite(cell.convert("RGBA"), ov).convert("RGB")
        cells.append(cell)
        for spec in a.annot:
            head, _, txt = spec.partition("|")
            idx = i
            if ":" in head and not head.startswith(("0.", "1.")):
                ci, head = head.split(":", 1)
                if ci.isdigit():
                    idx = int(ci)
            parts = head.split(",")
            if len(parts) == 4:
                anns.setdefault(idx, []).append(([float(x) for x in parts], txt))

    cols = a.cols or len(cells)
    rows = (len(cells) + cols - 1) // cols
    pad, gap = 22, 26
    label_h, title_h, foot_h = 92, (104 if a.sub else 64), (76 if a.foot else 26)
    cell_w = max(c.width for c in cells)
    W = pad * 2 + cols * cell_w + (cols - 1) * gap
    H = title_h + rows * (a.height + label_h) + (rows - 1) * gap + foot_h
    canvas = Image.new("RGB", (W, H), tuple(int(x) for x in a.bg.split(",")))
    d = ImageDraw.Draw(canvas)

    if a.title:
        d.text((pad, 16), a.title, font=font(34), fill=(18, 18, 18))
    if a.sub:
        d.text((pad, 58), a.sub, font=font(21, False), fill=(88, 88, 88))

    y = title_h
    for r in range(rows):
        x = pad
        for c in range(cols):
            i = r * cols + c
            if i >= len(cells):
                break
            cell = cells[i]
            m = metrics[i]
            ox = x + (cell_w - cell.width) // 2
            canvas.paste(cell, (ox, y))
            # 部位引线
            for (x0, y0, x1, y1), txt in anns.get(i, []):
                bx0, by0 = ox + x0 * cell.width, y + y0 * cell.height
                bx1, by1 = ox + x1 * cell.width, y + y1 * cell.height
                d.rectangle([bx0, by0, bx1, by1], outline=(200, 40, 30), width=3)
                ty = max(y + 8, by0 - 30)
                tw = d.textlength(txt, font=font(19))
                tx = min(max(pad, bx0), W - pad - tw - 8)
                d.rectangle([tx - 4, ty - 2, tx + tw + 4, ty + 24], fill=(255, 255, 255))
                d.text((tx, ty), txt, font=font(19), fill=(170, 30, 25))
            # 角标
            ly = y + a.height + 8
            d.text((x, ly), labels[i], font=font(22), fill=(25, 25, 25))
            bits = []
            if m.get("red") is not None:
                bits.append("红线 %s" % m["red"])
            if m.get("orange") is not None:
                bits.append("橙 %s" % m["orange"])
            if m.get("max_mm") is not None:
                bits.append("max %.1fmm" % m["max_mm"])
            red = any(m.get(k) not in (None, 0) for k in ("red",)) and (m.get("red") or 0) > 0
            col = (170, 30, 25) if red else (70, 70, 70)
            if bits:
                d.text((x, ly + 32), " · ".join(bits), font=font(19), fill=col)
            if m.get("gate") is not None:
                d.text((x, ly + 58), "gate %.2fmm" % m["gate"], font=font(17, False), fill=(110, 110, 110))
            x += cell_w + gap
        y += a.height + label_h + gap

    if a.foot:
        fy = H - foot_h + 8
        d.line([pad, fy - 10, W - pad, fy - 10], fill=(210, 210, 210), width=1)
        d.rectangle([pad, fy + 6, pad + 26, fy + 20], fill=(220, 60, 50))
        d.text((pad + 34, fy + 2), "红线（>2×gate）", font=font(18), fill=(60, 60, 60))
        d.rectangle([pad + 190, fy + 6, pad + 216, fy + 20], fill=(240, 150, 60))
        d.text((pad + 224, fy + 2), "橙线（gate–2×gate）", font=font(18), fill=(60, 60, 60))
        d.text((pad + 430, fy + 2), a.foot, font=font(18, False), fill=(80, 80, 80))

    canvas.save(a.out)
    print("REPORT %s %dx%d cols=%d cells=%d" % (a.out, W, H, cols, len(cells)), file=sys.stderr)


if __name__ == "__main__":
    main()
