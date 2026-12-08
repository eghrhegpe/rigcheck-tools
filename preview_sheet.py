# -*- coding: utf-8 -*-
"""preview_sheet.py — 预览拼图 + 数据水印（PIL，不依赖 bpy）。

    python3 _rigcheck/preview_sheet.py --spec spec.json --out sheet.png

spec.json:
{
  "title": "A · 拆件态：丛雨 46 件",
  "cols": 2,
  "panels": [{"path": "x.png", "label": "front · 逐对象一色"}],
  "footer": ["asset=congyu  mode=object  objects=46", "blender=5.2.5  tag=congyu  ..."]
}

水印分两层：每格底部写"视图 + 该格读数"，整张底部写"资产/模式/面集 sha/工具/时间"。
为什么：预览图离开目录就失去上下文，4000 张图里认不出哪张是哪一版（142/E1e 同源问题）。
"""
import argparse, json, os, time
from PIL import Image, ImageDraw, ImageFont

FONT_R = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
FONT_B = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
BG = (24, 24, 28)
FG = (235, 235, 235)
DIM = (170, 170, 175)
ACC = (255, 120, 90)


def font(size, bold=False):
    return ImageFont.truetype(FONT_B if bold else FONT_R, size)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pad", type=int, default=18)
    ap.add_argument("--label-h", type=int, default=34)
    ap.add_argument("--footer-h", type=int, default=0, help="0=按 footer 行数自动")
    a = ap.parse_args()
    sp = json.load(open(a.spec, encoding="utf-8"))
    panels = sp["panels"]
    cols = int(sp.get("cols", len(panels)))
    rows = (len(panels) + cols - 1) // cols
    imgs = []
    for p in panels:
        if p.get("type") == "text":          # 数据卡：不依赖图片，直接把读数写成一格
            imgs.append(None)
        else:
            imgs.append(Image.open(p["path"]).convert("RGB"))
    real = [i for i in imgs if i is not None]
    cw = max(i.width for i in real) if real else 700
    ch = max(i.height for i in real) if real else 900
    title_h = 56
    footer_lines = sp.get("footer", [])
    fh = a.footer_h or (len(footer_lines) * 24 + 20 if footer_lines else 0)
    W = cols * cw + (cols + 1) * a.pad
    H = title_h + rows * (ch + a.label_h) + rows * a.pad + fh + a.pad
    sheet = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(sheet)
    d.text((a.pad, 12), sp.get("title", ""), font=font(26, True), fill=FG)
    for idx, (p, im) in enumerate(zip(panels, imgs)):
        r, c = divmod(idx, cols)
        x = a.pad + c * (cw + a.pad)
        y = title_h + r * (ch + a.label_h + a.pad)
        if im is None:                        # 数据卡
            d.rectangle((x, y, x + cw, y + ch), fill=(34, 34, 40))
            ty = y + 24
            d.text((x + 22, ty), p.get("title", "数据卡"), font=font(22, True), fill=ACC)
            ty += 40
            for ln in p.get("lines", []):
                d.text((x + 22, ty), ln, font=font(17), fill=FG)
                ty += 27
        else:
            sheet.paste(im, (x + (cw - im.width) // 2, y))
        lab = p.get("label") or os.path.basename(p.get("path") or "数据卡")
        d.text((x + 6, y + ch + 6), lab, font=font(20), fill=FG)
        if p.get("sub"):
            d.text((x + cw - 6 - d.textlength(p["sub"], font=font(16)), y + ch + 9),
                   p["sub"], font=font(16), fill=DIM)
    if footer_lines:
        fy = H - fh + 4
        d.line((a.pad, fy - 8, W - a.pad, fy - 8), fill=(70, 70, 78), width=1)
        for i, ln in enumerate(footer_lines):
            d.text((a.pad, fy + i * 24), ln, font=font(18), fill=DIM)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    sheet.save(a.out)
    print("SHEET", a.out, "%dx%d" % sheet.size)


if __name__ == "__main__":
    main()
