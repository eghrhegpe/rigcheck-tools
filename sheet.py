# -*- coding: utf-8 -*-
"""sheet.py — 拼图画布（PIL，系统 python，不依赖 bpy）：网格 + 数据卡 + 页脚水印

    python3 _rigcheck/sheet.py --spec spec.json --out sheet.png [--mode panels]

为什么单独成文件（2026-12-08 T3）：拼图在仓里有 5 份实现——`contact_sheet`（网格+信息
面板）、`preview_sheet`（网格+数据卡，**已并入本文件**）、`legend_render`（色块图例，已退役）、
`shot_turnaround` 的 numpy 三联（归 T6）、簇外的 `vrt_report`。本文件是「网格类」的合并落点：
先接 preview_sheet，等 contact_sheet 稳定后接它的 index 模式。

**不并进 shotlib**：Blender 自带 python **没有 PIL**（实测 `import PIL` → No module），
所以拼图只能在系统 python 子进程里跑；shotlib 是 bpy 侧底座，两者不能混。

布局常数与字号都提到模块级（BG/FG/DIM/ACC/TITLE_H/PAD/LABEL_H），contact_sheet 迁移时
读同一组，才能保证「文字区域外像素不动」。

spec（--mode panels）:
{
  "title": "A · 拆件态：丛雨 46 件",
  "cols": 2,
  "panels": [{"path": "x.png", "label": "front · 逐对象一色", "sub": "46 objects"}],
  "footer": ["asset=congyu  mode=object  objects=46", "..."]
}
panels 里 `{"type":"text","title":..,"lines":[..]}` = 数据卡（不贴图，直接写读数）。
"""
import argparse
import json
import os

from PIL import Image, ImageDraw, ImageFont

FONT_R = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_B = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
BG = (24, 24, 28)
FG = (235, 235, 235)
DIM = (170, 170, 175)
ACC = (255, 120, 90)
TITLE_H = 56
TITLE_SIZE = 26
LABEL_SIZE = 20
SUB_SIZE = 16
CARD_TITLE_SIZE = 22
CARD_LINE_SIZE = 17
FOOTER_SIZE = 18
FOOTER_LINE_H = 24


def font(size, bold=False):
    return ImageFont.truetype(FONT_B if bold else FONT_R, size)


def draw_panels(sp, out, pad=18, label_h=34, footer_h=0):
    """网格 + 每格标签 + 整张页脚。返回 (W, H)。"""
    panels = sp["panels"]
    cols = int(sp.get("cols", len(panels)) or 1)
    rows = (len(panels) + cols - 1) // cols
    imgs = [None if p.get("type") == "text" else Image.open(p["path"]).convert("RGB")
            for p in panels]
    real = [i for i in imgs if i is not None]
    cw = max(i.width for i in real) if real else 700
    ch = max(i.height for i in real) if real else 900
    footer_lines = sp.get("footer", [])
    fh = footer_h or (len(footer_lines) * FOOTER_LINE_H + 20 if footer_lines else 0)
    W = cols * cw + (cols + 1) * pad
    H = TITLE_H + rows * (ch + label_h) + rows * pad + fh + pad
    sheet = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(sheet)
    d.text((pad, 12), sp.get("title", ""), font=font(TITLE_SIZE, True), fill=FG)
    for idx, (p, im) in enumerate(zip(panels, imgs)):
        r, c = divmod(idx, cols)
        x = pad + c * (cw + pad)
        y = TITLE_H + r * (ch + label_h + pad)
        if im is None:                        # 数据卡
            d.rectangle((x, y, x + cw, y + ch), fill=(34, 34, 40))
            ty = y + 24
            d.text((x + 22, ty), p.get("title", "数据卡"), font=font(CARD_TITLE_SIZE, True), fill=ACC)
            ty += 40
            for ln in p.get("lines", []):
                d.text((x + 22, ty), ln, font=font(CARD_LINE_SIZE), fill=FG)
                ty += 27
        else:
            sheet.paste(im, (x + (cw - im.width) // 2, y))
        lab = p.get("label") or os.path.basename(p.get("path") or "数据卡")
        d.text((x + 6, y + ch + 6), lab, font=font(LABEL_SIZE), fill=FG)
        if p.get("sub"):
            d.text((x + cw - 6 - d.textlength(p["sub"], font=font(SUB_SIZE)), y + ch + 9),
                   p["sub"], font=font(SUB_SIZE), fill=DIM)
    if footer_lines:
        fy = H - fh + 4
        d.line((pad, fy - 8, W - pad, fy - 8), fill=(70, 70, 78), width=1)
        for i, ln in enumerate(footer_lines):
            d.text((pad, fy + i * FOOTER_LINE_H), ln, font=font(FOOTER_SIZE), fill=DIM)
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    sheet.save(out)
    return sheet.size


MODES = {"panels": draw_panels}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--mode", default="panels", choices=sorted(MODES))
    ap.add_argument("--pad", type=int, default=18)
    ap.add_argument("--label-h", type=int, default=34)
    ap.add_argument("--footer-h", type=int, default=0, help="0=按 footer 行数自动")
    a = ap.parse_args()
    sp = json.load(open(a.spec, encoding="utf-8"))
    w, h = MODES[a.mode](sp, a.out, a.pad, a.label_h, a.footer_h)
    print("SHEET", a.out, "%dx%d" % (w, h))     # 输出格式与旧 preview_sheet 一致


if __name__ == "__main__":
    main()
